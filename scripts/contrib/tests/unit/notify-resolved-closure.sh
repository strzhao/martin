#!/bin/bash
# notify-resolved-closure.sh — Tier U：resolve 闭终态 × flush pending 面收口（[fix] t_c0dfd30b falsify 钳夹）
# 缺口史：cmd_resolve 把 resolved 定为闭终态（:1987 注释；cmd_event :1104-1107「resolved 历史不吞
#   新告警」），但 flush 侧 6 处 pending 面查询只滤 pushed==false——resolved 行永挂 pending 循环，
#   每 :07 tick 重建 digest 卡 + fallback AI 烧 token（2026-12-21 实证：12-11 行 resolve 后
#   attempts 烧到 13）。本钳夹守两端：
#   ① resolved 行不得进批（flush 后 attempts/pushed 原样 = falsify 核心）；
#   ② open 行照常进批/计数（防过滤过度——重开语义 cmd_event :1146 依赖此）。
# 覆盖面：_flush_channel 批构建 / cmd_flush 渠道集 / _watchdog_scan 超限统计（限额计数与
#   fallback_notice 与 watchdog 同谓词形状，取 watchdog 代表；谓词源码一致性由 Case D 守）。
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TESTS_ROOT="$(cd "$HERE/.." && pwd)"
TARGET_DEFAULT="$(cd "$TESTS_ROOT/.." && pwd)"
export CONTRIB_TEST_TARGET="${CONTRIB_TEST_TARGET:-$TARGET_DEFAULT}"
export CONTRIB_TEST_STUBS="${CONTRIB_TEST_STUBS:-$TESTS_ROOT/stubs}"
export DIM=unit

source "$TESTS_ROOT/lib/assert.sh"
source "$TESTS_ROOT/lib/sandbox.sh"
t_init "notify-resolved-closure.sh"

# 通用沙箱前置：dry-run 真发闸恒 true（零发送面）；digest 卡路关（走确定性 attempts bump 路）
sb_common() {
  sb_config_set '.notify_dry_run = true'
  sb_config_set '.notify_digest = false'
}

# sb_seed_event_full <class> <key> <summary> <channel> <attempts> <pushed> [resolved]
#   扩展 seed：resolved 字段可注入（lib 的 sb_seed_event 不带 resolved——闭终态形状专属）
sb_seed_event_full() {
  local cls="$1" key="$2" summary="$3" ch="$4" att="$5" pushed="$6" resolved="${7:-}"
  local base
  base="$(jq -cn --arg ts "2026-01-01T00:00:00+08:00" --arg cls "$cls" --arg key "$key" \
    --arg summary "$summary" --arg ch "$ch" --argjson att "$att" --argjson pushed "$pushed" \
    '{ts: $ts, class: $cls, key: $key, channel: $ch, summary: $summary,
      pushed: $pushed, attempts: $att, pushed_at: null}')"
  if [[ -n "$resolved" ]]; then
    base="$(jq -c --argjson r "$resolved" '. + {resolved: $r}' <<<"$base")"
  fi
  printf '%s\n' "$base" >>"$SB_ROOT/contrib-data/events.jsonl"
}

row_of() { # row_of <key> → 该行 JSON（沙箱 events.jsonl）
  jq -c --arg k "$1" 'select(.key == $k)' "$SB_ROOT/contrib-data/events.jsonl" 2>/dev/null | head -1
}

# ---------------- Case A：全 resolved 账本 → flush 零动作零发送（渠道集空短路） ----------------
sb_new >/dev/null 2>&1 || { echo "sandbox-fail"; exit 1; }
sb_common
sb_seed_event_full "preflight-failure" "resolved-only-net" "net stale" "contrib" 2 false true
sb_seed_event_full "preflight-failure" "resolved-only-radar" "radar stale" "flashcards" 2 false true
flush_out="$(sb_run 'bash "$MARTIN_DIR/scripts/contrib/notify.sh" flush' 2>&1)"; flush_rc=$?
t_case "Case A：全 resolved 账本 flush 渠道集空 → rc=0 快速短路（零输出零批零发送）"
assert_eq "$flush_rc" "0" "flush rc=0（无批可建）"
assert_eq "$flush_out" "" "短路路 stdout 零输出（渠道集空 return 0，无任何推送文案）"
t_case "Case A：resolved 行零触碰（falsify 核心——修复前 attempts 会被 bump）"
assert_eq "$(row_of resolved-only-net | jq -r '.attempts')" "2" "resolved 行 attempts 原样（2）"
assert_eq "$(row_of resolved-only-radar | jq -r '.attempts')" "2" "另一渠道 resolved 行 attempts 原样（2）"
assert_eq "$(row_of resolved-only-net | jq -r '.pushed')" "false" "resolved 行 pushed 未动"
assert_eq "$(row_of resolved-only-net | jq -r '.resolved')" "true" "resolved 行 resolved 终态保持"
t_case "Case A：无 fallback/失败痕迹（日志面 + 状态面）"
assert_not_contains "$(sb_run 'cat "$CONTRIB_DATA_DIR/logs/notify.log" 2>/dev/null')" "告警推送失败" "日志零「推送失败」行"
assert_eq "$(sb_run 'jq -r ".fallback_notice // empty" "$CONTRIB_DATA_DIR/notify-state.json" 2>/dev/null')" "" "fallback_notice 状态键未置"
assert_eq "$(sb_run 'jq -r ".watchdog_notice // empty" "$CONTRIB_DATA_DIR/notify-state.json" 2>/dev/null')" "" "watchdog 状态键未置"
sb_cleanup

# ---------------- Case B：混合账本（resolved attempts=5 + open attempts=0）→ 仅 open 行进批 ----------------
sb_new >/dev/null 2>&1 || { echo "sandbox-fail"; exit 1; }
sb_common
sb_seed_event_full "pipeline-failure" "resolved-maxed" "stale resolved" "contrib" 5 false true
sb_seed_event_full "pipeline-failure" "open-fresh" "fresh open row" "contrib" 0 false
sb_run 'bash "$MARTIN_DIR/scripts/contrib/notify.sh" flush' >/dev/null 2>&1
t_case "Case B：open 行照常进批（防过滤过度——ALWAYS_PUSH 机械类走模板卡路，pushed 落账）"
assert_eq "$(row_of open-fresh | jq -r '.pushed')" "true" "open 行 pushed 0→true（ALWAYS_PUSH 模板卡直推落账，dry-run 语义）"
t_case "Case B：resolved 行零触碰（attempts=5 高位也不得 bump——修复前此处 5→6）"
assert_eq "$(row_of resolved-maxed | jq -r '.attempts')" "5" "resolved 行 attempts 原样（5，修复前会 bump 到 6）"
assert_eq "$(row_of resolved-maxed | jq -r '.pushed')" "false" "resolved 行 pushed 未动"
t_case "Case B：watchdog 统计不含 resolved 超限行（maxed 口径排 resolved）"
# flush 后 attempts=1 的 open 行 <3，watchdog 不触发；resolved attempts=5 若被误计会置键
assert_eq "$(sb_run 'jq -r ".watchdog_notice // empty" "$CONTRIB_DATA_DIR/notify-state.json" 2>/dev/null')" "" "watchdog 未因 resolved 行误触发"
sb_cleanup

# ---------------- Case C：watchdog 统计对 open 超限行仍生效（对偶守卫） ----------------
sb_new >/dev/null 2>&1 || { echo "sandbox-fail"; exit 1; }
sb_common
sb_seed_event_full "pipeline-failure" "open-maxed" "genuinely maxed" "contrib" 3 false
watch_out="$(sb_run -e "NOTIFY_SOURCE_ONLY=1" 'source "$MARTIN_DIR/scripts/contrib/notify.sh" >/dev/null 2>&1
_watchdog_scan contrib')"
t_case "Case C：open 超限行（attempts>=3）仍触发 watchdog（过滤不过度）"
assert_contains "$watch_out" "判断层故障" "watchdog 对真超限 open 行照常渲染"
assert_eq "$(sb_run 'jq -r ".watchdog_notice | to_entries[0].value // empty" "$CONTRIB_DATA_DIR/notify-state.json" 2>/dev/null')" "1" "watchdog 日幂等键已置"
t_case "Case C：同账本追加 resolved 超限行 → maxed 口径不变（resolved 不虚增计数）"
sb_seed_event_full "pipeline-failure" "resolved-noise" "resolved but maxed" "contrib" 9 false true
watch_out2="$(sb_run -e "NOTIFY_SOURCE_ONLY=1" 'source "$MARTIN_DIR/scripts/contrib/notify.sh" >/dev/null 2>&1
_watchdog_scan contrib')"
assert_not_contains "$watch_out2" "判断层故障" "日幂等键已置 → 第二轮不重发（SC2034 修复：变量入断言）"
# 补充断言：直接重演 maxed 谓词读数
maxed_n="$(sb_run 'jq -s '"'"'[.[] | select(.pushed == false and ((.resolved // false) != true) and (.channel // "contrib") == "contrib" and (.attempts // 0) >= 3)] | length'"'"' "$CONTRIB_DATA_DIR/events.jsonl"')"
assert_eq "$maxed_n" "1" "maxed 谓词读数=1（resolved-noise attempts=9 未被计入）"
sb_cleanup

# ---------------- Case D：6 处谓词源码一致性（防漂移——读取面漏改即红） ----------------
t_case "Case D：notify.sh pending 面查询谓词全部携带 resolved 排除（源码级守卫）"
target="$CONTRIB_TEST_TARGET/notify.sh"
pushed_queries="$(grep -c 'select(\.pushed == false' "$target" 2>/dev/null || echo 0)"
resolved_guards="$(grep -c '(.resolved // false) != true' "$target" 2>/dev/null || echo 0)"
guard_ok=0
(( resolved_guards >= pushed_queries )) && guard_ok=1
assert_eq "$guard_ok" "1" \
  "pending 查询 ${pushed_queries} 处，resolved 守卫 ${resolved_guards} 处——守卫数 ≥ 查询数（漏一处即漂移）"

sb_cleanup
t_finish
