#!/usr/bin/env bash
# Kimi 新旧套餐额度解析回归：bash / node 共用假 curl，零真实网络、零真实 HOME。
set -u

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SELF_DIR/.." && pwd)"
SAGE_SH="$ROOT_DIR/statusline-sage.sh"
MJS="$ROOT_DIR/statusline.mjs"
ORIG_PATH="$PATH"
TMP_ROOT="$(mktemp -d /tmp/statusline-kimi-quota.XXXXXX)"
trap 'rm -rf "$TMP_ROOT"' EXIT

PASS=0
FAIL=0

strip_ansi() { sed $'s/\033\\[[0-9;]*m//g'; }
assert_contains() {
  local haystack="$1" needle="$2" msg="$3"
  case "$haystack" in
    *"$needle"*) PASS=$((PASS + 1)); echo "  PASS: $msg" ;;
    *) FAIL=$((FAIL + 1)); echo "  FAIL: $msg (expected [$needle] in [$haystack])" ;;
  esac
}
assert_not_contains() {
  local haystack="$1" needle="$2" msg="$3"
  case "$haystack" in
    *"$needle"*) FAIL=$((FAIL + 1)); echo "  FAIL: $msg (unexpected [$needle] in [$haystack])" ;;
    *) PASS=$((PASS + 1)); echo "  PASS: $msg" ;;
  esac
}

mkdir -p "$TMP_ROOT/bin"
cat > "$TMP_ROOT/bin/curl" <<'EOF'
#!/usr/bin/env bash
cat "$KIMI_TEST_RESPONSE"
EOF
chmod +x "$TMP_ROOT/bin/curl"

cat > "$TMP_ROOT/monthly.json" <<'EOF'
{
  "usage": {"limit":"100","remaining":"100","resetTime":"2026-12-31T19:09:16Z"},
  "limits": [{
    "window": {"duration":300,"timeUnit":"TIME_UNIT_MINUTE"},
    "detail": {"limit":"100","used":"99","remaining":"1","resetTime":"2026-12-28T16:09:16Z"}
  }],
  "usages": {
    "limit_5h": {"used_ratio":0.1444,"reset_time":"2026-12-28T16:09:15Z"},
    "limit_month_total": {"used_ratio":0.6686,"reset_time":"2027-01-13T19:09:26Z"},
    "limit_month_code": {"used_ratio":0.9876,"reset_time":"2027-01-13T19:09:26Z"}
  }
}
EOF

cat > "$TMP_ROOT/legacy.json" <<'EOF'
{
  "usage": {"limit":"100","used":"15","remaining":"85","resetTime":"2027-01-03T00:00:00Z"},
  "limits": [{
    "window": {"duration":300,"timeUnit":"TIME_UNIT_MINUTE"},
    "detail": {"limit":"100","used":"18","remaining":"82","resetTime":"2026-12-28T16:00:00Z"}
  }]
}
EOF

run_statusline() { # <bash|node> <fixture> <case-id>
  local impl="$1" fixture="$2" case_id="$3"
  local home="$TMP_ROOT/home-$case_id"
  mkdir -p "$home/.claude" "$home/proj" "$home/tmp"
  printf '{}\n' > "$home/.claude/settings.json"
  local input='{"session_id":"rt-kimi-'"$case_id"'","model":{"display_name":"K3 Test"},"workspace":{"current_dir":"'"$home"'/proj"},"context_window":{"used_percentage":1}}'
  if [ "$impl" = "bash" ]; then
    printf '%s' "$input" | env -i \
      HOME="$home" PATH="$TMP_ROOT/bin:$ORIG_PATH" TMPDIR="$home/tmp" COLUMNS=240 \
      KIMI_TEST_RESPONSE="$fixture" \
      ANTHROPIC_AUTH_TOKEN="fake-kimi-token" \
      ANTHROPIC_BASE_URL="https://api.kimi.com/coding/" \
      ANTHROPIC_MODEL="k3-test" \
      bash "$SAGE_SH" 2>/dev/null | strip_ansi
  else
    printf '%s' "$input" | env -i \
      HOME="$home" PATH="$TMP_ROOT/bin:$ORIG_PATH" TMPDIR="$home/tmp" COLUMNS=240 \
      KIMI_TEST_RESPONSE="$fixture" \
      ANTHROPIC_AUTH_TOKEN="fake-kimi-token" \
      ANTHROPIC_BASE_URL="https://api.kimi.com/coding/" \
      ANTHROPIC_MODEL="k3-test" \
      node "$MJS" 2>/dev/null | strip_ansi
  fi
}

echo "Case 1: bash 新套餐使用 ratio 5h + 月度总池，忽略旧 usage=0 与 Code 拆分"
OUT="$(run_statusline bash "$TMP_ROOT/monthly.json" monthly-bash)"
assert_contains "$OUT" "KIMI 5h:14% mo:67%" "bash renders 5h and monthly total"
assert_not_contains "$OUT" "wk:" "bash does not mislabel monthly as weekly"
assert_not_contains "$OUT" "99%" "bash ignores legacy 5h and month_code when ratio pools exist"

echo "Case 2: node 新套餐使用 ratio 5h + 月度总池"
OUT="$(run_statusline node "$TMP_ROOT/monthly.json" monthly-node)"
assert_contains "$OUT" "5h 14% · 月 67%" "node renders 5h and monthly total"
assert_not_contains "$OUT" "周 0%" "node does not render synthetic legacy weekly zero"
assert_not_contains "$OUT" "99%" "node ignores legacy 5h and month_code when ratio pools exist"

echo "Case 3: bash 旧套餐保留 5h + 周额度回退"
OUT="$(run_statusline bash "$TMP_ROOT/legacy.json" legacy-bash)"
assert_contains "$OUT" "KIMI 5h:18% wk:15%" "bash preserves legacy weekly fallback"
assert_not_contains "$OUT" "mo:" "bash does not invent a monthly pool"

echo "Case 4: node 旧套餐保留 5h + 周额度回退"
OUT="$(run_statusline node "$TMP_ROOT/legacy.json" legacy-node)"
assert_contains "$OUT" "5h 18% · 周 15%" "node preserves legacy weekly fallback"
assert_not_contains "$OUT" "月 " "node does not invent a monthly pool"

echo ""
echo "Summary: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
