#!/usr/bin/env bash
# =============================================================================
# statusline-antigravity.test.sh — Antigravity CLI 适配单元测试
# 兼容 macOS bash 3.2，不触碰真实 $HOME
# =============================================================================
set -u

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SELF_DIR/.." && pwd)"
SAGE_SH="$ROOT_DIR/statusline-sage.sh"
INSTALL_SH="$ROOT_DIR/install.sh"

TMP_ROOT="$(mktemp -d /tmp/statusline-agy-test.XXXXXX)"
trap 'rm -rf "$TMP_ROOT"' EXIT

PASS=0
FAIL=0

strip_ansi() {
  sed $'s/\033\\[[0-9;]*m//g'
}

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

# 准备隔离 HOME：故意塞入 Claude GLM settings，验证 Antigravity 模式绝不误读
FAKE_HOME="$TMP_ROOT/home"
mkdir -p "$FAKE_HOME/.claude" "$FAKE_HOME/.gemini/antigravity-cli"
cat > "$FAKE_HOME/.claude/settings.json" <<'JSON'
{
  "env": {
    "ANTHROPIC_BASE_URL": "https://open.bigmodel.cn/api/anthropic",
    "ANTHROPIC_AUTH_TOKEN": "fake-glm-token-should-not-be-used",
    "ANTHROPIC_MODEL": "glm-5.2"
  }
}
JSON

run_agy() {
  local payload="$1"
  HOME="$FAKE_HOME" ANTHROPIC_BASE_URL="" ANTHROPIC_AUTH_TOKEN="" ANTHROPIC_MODEL="" \
    bash "$SAGE_SH" <<< "$payload"
}

echo "Case 1: Full Antigravity payload (weekly quota + plan_tier + cycle_mode)"
OUT1="$(run_agy '{
  "product": "antigravity",
  "cwd": "'"$ROOT_DIR"'",
  "workspace": {"current_dir": "'"$ROOT_DIR"'", "project_dir": "'"$ROOT_DIR"'"},
  "model": {"id": "Gemini 4 Neon (Medium)", "display_name": "Gemini 4 Neon (Medium)", "effort": "medium"},
  "context_window": {"used_percentage": 14.24, "remaining_percentage": 85.76},
  "quota": {
    "gemini-weekly": {"remaining_fraction": 0.9378, "reset_time": "2026-07-06T07:50:32Z", "reset_in_seconds": 560580}
  },
  "plan_tier": "Pro",
  "cycle_mode": "plan"
}' | strip_ansi)"
assert_contains "$OUT1" "AGY wk:6%" "renders single weekly bucket as used%"
assert_contains "$OUT1" "Pro · Gemini 4 Neon (Medium)" "renders plan_tier · model identity cluster"
assert_contains "$OUT1" "ctx 14%" "renders context percentage"
assert_contains "$OUT1" "plan" "renders cycle_mode"
assert_not_contains "$OUT1" "GLM" "does not leak Claude GLM quota"
assert_not_contains "$OUT1" "KIMI" "does not leak Kimi quota"
assert_eq "$(printf '%s\n' "$OUT1" | wc -l | tr -d ' ')" "1" "single-line output"

echo "Case 2: Dual-bucket quota (5h + weekly sorted by reset_in_seconds)"
OUT2="$(run_agy '{
  "product": "antigravity",
  "cwd": "/tmp",
  "model": {"display_name": "Gemini 4 Carbon (High)"},
  "context_window": {"remaining_percentage": 75.0},
  "quota": {
    "gemini-weekly": {"remaining_fraction": 0.65, "reset_in_seconds": 400000},
    "gemini-5h": {"remaining_fraction": 0.88, "reset_in_seconds": 10800}
  }
}' | strip_ansi)"
assert_contains "$OUT2" "AGY 5h:12% wk:35%" "sorts and renders 5h and wk buckets"
assert_contains "$OUT2" "Gemini 4 Carbon (High)" "renders model without plan_tier"
assert_not_contains "$OUT2" " · Gemini 4 Carbon" "no dangling dot when plan_tier omitted"
assert_contains "$OUT2" "ctx 25%" "computes ctx from remaining_percentage"

echo "Case 3: Fail-open when quota disabled / empty / model null"
OUT3="$(run_agy '{
  "product": "antigravity",
  "cwd": "/tmp",
  "model": null,
  "context_window": null,
  "quota": {
    "gemini-weekly": {"remaining_fraction": 0.5, "disabled": true}
  }
}' | strip_ansi)"
assert_contains "$OUT3" "·tmp" "falls back to cwd basename"
assert_not_contains "$OUT3" "AGY" "hides quota when all buckets disabled"
assert_not_contains "$OUT3" "GLM" "does not fall back to GLM"

echo "Case 4: Multi-family quota with unused 5h (missing reset_in_seconds) does not swap 5h/wk"
OUT4="$(run_agy '{
  "product": "antigravity",
  "cwd": "/tmp",
  "model": {"id": "Gemini Neon (Medium)", "display_name": "Gemini Neon (Medium)"},
  "quota": {
    "gemini-weekly": {"remaining_fraction": 0.8538, "reset_in_seconds": 506000},
    "gemini-5h": {"remaining_fraction": 1.0},
    "3p-weekly": {"remaining_fraction": 0.8584, "reset_in_seconds": 515000},
    "3p-5h": {"remaining_fraction": 1.0}
  }
}' | strip_ansi)"
assert_contains "$OUT4" "AGY 5h:0% wk:15%" "Gemini model maps gemini-5h(0%) and gemini-weekly(15%) accurately"

echo "Case 5: Multi-family quota selects 3p buckets for Claude/GPT models"
OUT5="$(run_agy '{
  "product": "antigravity",
  "cwd": "/tmp",
  "model": {"id": "Claude Opus 5.5", "display_name": "Claude Opus 5.5"},
  "quota": {
    "gemini-weekly": {"remaining_fraction": 0.8538, "reset_in_seconds": 506000},
    "gemini-5h": {"remaining_fraction": 0.9913, "reset_in_seconds": 16800},
    "3p-weekly": {"remaining_fraction": 0.8584, "reset_in_seconds": 515000},
    "3p-5h": {"remaining_fraction": 1.0}
  }
}' | strip_ansi)"
assert_contains "$OUT5" "AGY 5h:0% wk:14%" "Claude model selects 3p-5h(0%) and 3p-weekly(14%)"

echo "Case 6: install.sh --antigravity in isolated HOME"
printf '{"colorScheme":"dark","model":"Gemini Neon (Medium)"}\n' > "$FAKE_HOME/.gemini/antigravity-cli/settings.json"
HOME="$FAKE_HOME" bash "$INSTALL_SH" --antigravity >/dev/null
assert_eq "$(test -x "$FAKE_HOME/.gemini/antigravity-cli/statusline-sage.sh" && echo yes || echo no)" "yes" "installs executable script"
assert_eq "$(jq -r '.statusLine.type' "$FAKE_HOME/.gemini/antigravity-cli/settings.json")" "command" "sets statusLine.type"
assert_eq "$(jq -r '.statusLine.enabled' "$FAKE_HOME/.gemini/antigravity-cli/settings.json")" "true" "sets statusLine.enabled=true"
assert_eq "$(jq -r '.statusLine.command' "$FAKE_HOME/.gemini/antigravity-cli/settings.json")" "bash $FAKE_HOME/.gemini/antigravity-cli/statusline-sage.sh" "sets statusLine.command"
assert_eq "$(jq -r '.colorScheme' "$FAKE_HOME/.gemini/antigravity-cli/settings.json")" "dark" "preserves existing settings"

echo ""
echo "Summary: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
