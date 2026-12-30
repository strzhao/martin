#!/usr/bin/env bash
# =============================================================================
# statusline-session-id.test.sh — 会话标识（sid <uuid>）单元测试
# 覆盖：bash 版 Claude Code 模式 / bash 版 Antigravity 模式（含 .conversation_id 回落）/
#       node 镜像版（~/.claude/statusline.mjs 同形态）
# 兼容 macOS bash 3.2，不触碰真实 $HOME；假 sid 用 rt- 前缀（真实 session_id 为 UUID 不撞）
# =============================================================================
set -u

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SELF_DIR/.." && pwd)"
SAGE_SH="$ROOT_DIR/statusline-sage.sh"
MJS="${RT_MJS:-$ROOT_DIR/statusline.mjs}"

TMP_ROOT="$(mktemp -d /tmp/statusline-sid-test.XXXXXX)"
trap 'rm -rf "$TMP_ROOT"; rm -f "${TMPDIR:-/tmp}"/cc-sl-rt-sid-*.git /tmp/cc-sl-rt-sid-*.git 2>/dev/null' EXIT

PASS=0
FAIL=0

strip_ansi() {
  sed $'s/\033\\[[0-9;]*m//g'
}

rstrip() { printf '%s' "$1" | LC_ALL=C sed -e 's/[[:space:]]*$//'; }

assert_contains() {
  local haystack="$1" needle="$2" msg="$3"
  case "$haystack" in
    *"$needle"*) PASS=$((PASS + 1)); echo "  PASS: $msg" ;;
    *)           FAIL=$((FAIL + 1)); echo "  FAIL: $msg (expected [$needle] in [$haystack])" ;;
  esac
}

assert_not_contains() {
  local haystack="$1" needle="$2" msg="$3"
  case "$haystack" in
    *"$needle"*) FAIL=$((FAIL + 1)); echo "  FAIL: $msg (unexpected [$needle] in [$haystack])" ;;
    *)           PASS=$((PASS + 1)); echo "  PASS: $msg" ;;
  esac
}

assert_eq() {
  local actual="$1" expected="$2" msg="$3"
  if [ "$actual" = "$expected" ]; then
    PASS=$((PASS + 1)); echo "  PASS: $msg"
  else
    FAIL=$((FAIL + 1)); echo "  FAIL: $msg (expected [$expected], got [$actual])"
  fi
}

# 隔离 HOME + env -i（剥离进程 ANTHROPIC_*，防读真实 provider 打真网——rt-lib 同款纪律）：
# 空 settings（无 env 块）→ 限额/套餐段必然隐藏、零网络
RT_PATH="$PATH"
FAKE_HOME="$TMP_ROOT/home"
mkdir -p "$FAKE_HOME/.claude"
printf '{}\n' > "$FAKE_HOME/.claude/settings.json"

SID_CC="rt-sid-cc-$(head -c 8 /dev/urandom | LC_ALL=C od -An -tx1 | tr -d ' \n')"
SID_AGY="rt-sid-agy-$(head -c 8 /dev/urandom | LC_ALL=C od -An -tx1 | tr -d ' \n')"
SID_CID="rt-sid-cid-$(head -c 8 /dev/urandom | LC_ALL=C od -An -tx1 | tr -d ' \n')"
SID_NODE="rt-sid-node-$(head -c 8 /dev/urandom | LC_ALL=C od -An -tx1 | tr -d ' \n')"

run_bash() { env -i HOME="$FAKE_HOME" PATH="$RT_PATH" bash "$SAGE_SH" <<< "$1" | strip_ansi; }
run_node() { env -i HOME="$FAKE_HOME" PATH="$RT_PATH" COLUMNS=200 node "$MJS" <<< "$1" 2>/dev/null | strip_ansi; }

echo "Case 1: bash Claude Code 模式渲染行尾 sid（行尾锚定 + 单行）"
OUT1="$(run_bash '{"session_id":"'"$SID_CC"'","model":{"display_name":"TestModel-1"},"workspace":{"current_dir":"/tmp"},"context_window":{"used_percentage":42}}')"
assert_contains "$OUT1" "sid $SID_CC" "renders trailing sid segment"
assert_contains "$(rstrip "$OUT1")" "$SID_CC" "sid 位于行尾（rstrip 后以其结尾）"
assert_eq "$(printf '%s\n' "$OUT1" | wc -l | tr -d ' ')" "1" "single-line output"
assert_not_contains "$OUT1" "GLM" "无限额区（无 base_url fail-open）"

echo "Case 2: bash 缺 session_id / conversation_id 时整段隐藏"
OUT2="$(run_bash '{"model":{"display_name":"TestModel-1"},"workspace":{"current_dir":"/tmp"}}')"
assert_not_contains "$OUT2" "$SID_CC" "无 sid 值上屏"
assert_not_contains "$OUT2" "sid " "无 sid 标签悬挂"

echo "Case 3: bash Antigravity 模式渲染 .session_id"
OUT3="$(run_bash '{
  "product": "antigravity",
  "cwd": "/tmp",
  "session_id": "'"$SID_AGY"'",
  "conversation_id": "'"$SID_AGY"'",
  "model": {"display_name": "Gemini 4 Neon (Medium)"},
  "context_window": {"used_percentage": 14},
  "plan_tier": "Pro"
}' | strip_ansi)"
assert_contains "$OUT3" "sid $SID_AGY" "agy 模式渲染 sid"

echo "Case 4: bash Antigravity 旧版仅 .conversation_id 时回落"
OUT4="$(run_bash '{
  "product": "antigravity",
  "cwd": "/tmp",
  "conversation_id": "'"$SID_CID"'",
  "model": {"display_name": "Gemini 4 Neon (Medium)"}
}' | strip_ansi)"
assert_contains "$OUT4" "sid $SID_CID" "falls back to conversation_id"

echo "Case 5: node 镜像版渲染 sid（宽终端不裁剪）"
if [ -f "$MJS" ]; then
  OUT5="$(run_node '{"session_id":"'"$SID_NODE"'","model":{"display_name":"TestModel-1"},"workspace":{"current_dir":"'"$ROOT_DIR"'"}}')"
  assert_contains "$OUT5" "sid $SID_NODE" "mjs renders sid segment"
  assert_eq "$(printf '%s\n' "$OUT5" | wc -l | tr -d ' ')" "1" "mjs single-line output"
  OUT6="$(run_node '{"model":{"display_name":"TestModel-1"},"workspace":{"current_dir":"'"$ROOT_DIR"'"}}')"
  assert_eq "$?" "0" "mjs 缺 session_id 时 exit 0"
  assert_not_contains "$OUT6" "$SID_NODE" "mjs 无 sid 值上屏"
else
  echo "  SKIP: $MJS 不存在（仅测 bash 版）"
fi

echo ""
echo "Summary: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
