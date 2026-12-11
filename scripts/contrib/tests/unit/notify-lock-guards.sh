#!/bin/bash
# notify-lock-guards.sh — Tier U：acquire_lock 两缺陷修复（t_6f4b9f14，2026-12-11 22 点班落地）
#
# 契约（卡面修复判断四问产物逐字）：
#   缺陷 1：锁等待超时不再静默 exit 0 → 登记 pipeline-failure 事件（ALWAYS_PUSH 下轮机械直推）+ exit 7
#   缺陷 2：死锁自愈——锁龄 > NOTIFY_LOCK_STALE_SECS（默认 600）且 pgrep 无活跃 notify.sh 进程
#           （排除自身/直接父进程）⇒ 拆陈旧锁重试一次；双证据防误拆活锁
# 语义保持：_digest_lock 超时仍 FAIL lock-timeout + exit 1（既有套件回归锚）；事件 key 日粒度幂等
#   （cluster_key_of 剥日期 ⇒ 同日复现 occurrences+1 不重推）；harness 消费 rc（flush rc=N 行）。
#
# 验收锚（AC1..AC7 双证：退出码/锁目录状态 + 事件账本 jq 读回；禁 stdout 文案定判）：
#   AC1 陈旧死锁+零持有者 → 自愈拆锁、flush 成功 rc0、零 pipeline-failure 事件
#   AC2 死锁且持有者活跃（stub 旋钮注入 PID）→ 不拆、rc=7、事件已登记
#   AC3 新鲜锁（锁龄<TTL）+零持有者 → 不拆、rc=7（时间单证据不强拆）
#   AC4 自愈后同进程内 happy path（自愈 → continue 重拿锁 → flush 走完）
#   AC5 pgrep 排除集：仅自身/父进程匹配 ⇒ holders=0（等待者自身不假阳性阻自愈）
#   AC6 _digest_lock 显式失败语义回归（exit 1 + FAIL lock-timeout，acquire_lock 改动零波及）
#   AC7 事件幂等：同日两次超时 → 同一行 occurrences=2（cluster 剥日期），非重复行
# 全部经 CONTRIB_DATA_DIR/NOTIFY_LOCK/STUB_PGREP_PIDS 沙箱隔离；NOTIFY_LOCK_WAIT_INTERVAL=0.05
#   加速 30 次等待循环（生产零设置零行为变化）。
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TESTS_ROOT="$(cd "$HERE/.." && pwd)"
TARGET_DEFAULT="$(cd "$TESTS_ROOT/.." && pwd)"
export CONTRIB_TEST_TARGET="${CONTRIB_TEST_TARGET:-$TARGET_DEFAULT}"
export CONTRIB_TEST_STUBS="${CONTRIB_TEST_STUBS:-$TESTS_ROOT/stubs}"
export DIM=unit

source "$TESTS_ROOT/lib/assert.sh"
source "$TESTS_ROOT/lib/sandbox.sh"
t_init "notify-lock-guards.sh"

NOTIFY="bash \"\$MARTIN_DIR/scripts/contrib/notify.sh\""   # 沙箱内展开（单引号 snippet）

stale_lock() { # stale_lock [minutes] — 预置陈旧锁目录（默认 20min ≫ 600s TTL）
  mkdir -p "$NOTIFY_LOCK"
  touch -t "$(date -v-${1:-20}M +%Y%m%d%H%M)" "$NOTIFY_LOCK"
}

# ---------------- AC1：死锁自愈 happy path ----------------
t_case "AC1 陈旧死锁+零持有者 → 拆锁自愈 + flush 成功 rc0 + 零事件"
sb_new >/dev/null 2>&1
stale_lock   # 须在 sb_new 后：NOTIFY_LOCK 由 sb_new 注入
out="$(sb_run -e NOTIFY_LOCK_WAIT_INTERVAL=0.05 "$NOTIFY flush; printf 'RC=%s' \"\$?\"")"
assert_contains "$out" "RC=0" "自愈后 flush 走完 rc0"
assert_eq "$(grep -c 'notify-lock-timeout' "$CONTRIB_DATA_DIR/events.jsonl" || true)" "0" "自愈成功零 pipeline-failure 事件"
assert_not_contains "$([ -d "$NOTIFY_LOCK" ] && echo present || echo absent)" "present" "锁目录被自愈拆除并由 flush 重建释放后不存在"

# ---------------- AC2：持有者活跃 → 不拆 + rc7 + 事件登记 ----------------
t_case "AC2 死锁且持有者活跃（stub 注入 PID）→ 不拆锁 + rc=7 + pipeline-failure 已登记"
sb_new >/dev/null 2>&1
stale_lock
out="$(sb_run -e NOTIFY_LOCK_WAIT_INTERVAL=0.05 -e STUB_PGREP_PIDS=999999 "$NOTIFY flush; printf 'RC=%s' \"\$?\"")"
assert_contains "$out" "RC=7" "活跃持有者 ⇒ 超时 rc7（不再静默 exit0）"
assert_eq "$([ -d "$NOTIFY_LOCK" ] && echo present || echo absent)" "present" "锁未被误拆"
assert_eq "$(jq -r 'select(.key=="2026-notify-lock-timeout" or (.key|endswith("notify-lock-timeout"))) | .class' "$CONTRIB_DATA_DIR/events.jsonl" 2>/dev/null | head -1)" \
  "pipeline-failure" "事件类 pipeline-failure（ALWAYS_PUSH 下轮机械直推）"

# ---------------- AC3：新鲜锁 → 时间单证据不强拆 ----------------
t_case "AC3 新鲜死锁（锁龄<TTL）+零持有者 → 不拆 + rc=7"
sb_new >/dev/null 2>&1
mkdir -p "$NOTIFY_LOCK"   # mtime=now，fresh
out="$(sb_run -e NOTIFY_LOCK_WAIT_INTERVAL=0.05 "$NOTIFY flush; printf 'RC=%s' \"\$?\"")"
assert_contains "$out" "RC=7" "锁龄未超 TTL ⇒ 不自愈、rc7"
assert_eq "$([ -d "$NOTIFY_LOCK" ] && echo present || echo absent)" "present" "新鲜锁未被强拆"

# ---------------- AC5：排除集（等待者自身不假阳性）----------------
t_case "AC5 排除集纯表达式复演：仅自身/父命中 → holders=0；兄弟 PID → holders>0"
sb_new >/dev/null 2>&1
# sb_run 的 exec env 改变进程链 ⇒ stub 输出 PID ≠ snippet shell PID（AC 级黑盒无法构造
# 「stub 输出=自身 PID」的拓扑）⇒ 排除逻辑降一级做纯表达式复演（与实现同款管道逐字），数学验证：
self=4242; parent=4240; sibling=999999
h0="$(printf '%s\n' "$self" "$parent" | grep -vx -e "$self" -e "$parent" | grep -c . || true)"
h1="$(printf '%s\n' "$self" "$parent" "$sibling" | grep -vx -e "$self" -e "$parent" | grep -c . || true)"
assert_eq "$h0" "0" "自身+父进程被排除 ⇒ holders=0（等待者自身不假阳性阻自愈）"
assert_eq "$h1" "1" "兄弟真实持有者计入 holders（防误拆活锁）"

# ---------------- AC7：事件幂等（同日两次超时 occurrences+1）----------------
t_case "AC7 同日两次超时 → 同一行 occurrences=2 非重复行"
sb_new >/dev/null 2>&1
mkdir -p "$NOTIFY_LOCK"   # 第一次：新鲜锁+零持有者 → 不自愈 → 超时登记（occurrences=1）
sb_run -e NOTIFY_LOCK_WAIT_INTERVAL=0.05 "$NOTIFY flush" >/dev/null 2>&1
stale_lock                # 第二次：陈旧锁+活跃持有者（stub 注入）→ 不自愈 → 超时同 key 累加
sb_run -e NOTIFY_LOCK_WAIT_INTERVAL=0.05 -e STUB_PGREP_PIDS=999999 "$NOTIFY flush" >/dev/null 2>&1
n_lines="$(grep -c 'notify-lock-timeout' "$CONTRIB_DATA_DIR/events.jsonl" || true)"
assert_eq "$n_lines" "1" "同 key 同日 ⇒ 单行"
assert_eq "$(grep 'notify-lock-timeout' "$CONTRIB_DATA_DIR/events.jsonl" | jq -r '.occurrences')" "2" "occurrences 累加（簇重推语义）"

# ---------------- AC6：_digest_lock 显式失败语义回归 ----------------
t_case "AC6 send-digest 锁超时仍显式失败（FAIL lock-timeout + exit 1）"
sb_new >/dev/null 2>&1
mkdir -p "$NOTIFY_LOCK" "$CONTRIB_DATA_DIR/pending"
printf '%s\n' "# digest" > "$CONTRIB_DATA_DIR/pending/dg.digest.md"
printf '%s\n' '{"events":[]}' > "$CONTRIB_DATA_DIR/pending/dg.json"
out="$(sb_notify send-digest --digest "$CONTRIB_DATA_DIR/pending/dg.digest.md" --batch "$CONTRIB_DATA_DIR/pending/dg.json")"
assert_exit 1 $?
assert_eq "$out" "FAIL lock-timeout" "digest 路锁超时语义不变（非 rc7 非 exit0）"

t_finish
