#!/bin/bash
# t1_holdings.acceptance.test.sh — hkstock 持仓文件与校验器契约验收（红队，黑盒）
# 覆盖谓词：3.P1 / 3.P2 / 3.P3 / 3.P4
# 依据：设计文档「C1 holdings 契约」+「隐私契约」+「validate_holdings.py CLI 契约」
#   - git check-ignore -v hkstock-data exit 0（martin 仓内）
#   - holdings.yaml 合法 YAML ∧ accounts 键存在
#   - martin git 追踪文件中 hkstock-data 引用零命中（negate 不入库）
#   - validator：合法 exit 0 + stdout 含 valid；非法 exit != 0 + stderr 非空；缺文件 exit 2
#   ⚠️ 3.P4 非法 fixture 全部在 /tmp 自建，绝不触碰真实 holdings.yaml
# 用法：bash t1_holdings.acceptance.test.sh
# 退出码：0 = 全绿；非 0 = 有 FAIL
set -u

MARTIN_ROOT="${MARTIN_ROOT:-/Users/stringzhao/workspace/martin}"
DATA_ROOT="${HKSTOCK_DATA_DIR:-$HOME/.hermes/hkstock-data}"; export DATA_ROOT  # 数据根 2026-12-28 迁出仓外，仓内 hkstock-data 只是 symlink
HOLDINGS="$DATA_ROOT/holdings.yaml"
VALIDATOR="$MARTIN_ROOT/scripts/hkstock/validate_holdings.py"
TMPDIR_T1="$(mktemp -d /tmp/t1-hkstock-accept.XXXXXX)"
trap 'rm -rf "$TMPDIR_T1"' EXIT

FAIL_COUNT=0

fail() {
  printf 'FAIL %s: %s\n' "$1" "$2"
  FAIL_COUNT=$((FAIL_COUNT + 1))
}

pass() {
  printf 'PASS %s\n' "$1"
}

echo "== t1_holdings: holdings 契约 + 校验器契约 + 隐私契约验收 =="

# --- 3.P1: git check-ignore -v hkstock-data exit == 0 ---
ci_out="$(git -C "$MARTIN_ROOT" check-ignore -v hkstock-data 2>&1)"
ci_rc=$?
if [[ $ci_rc -eq 0 ]]; then
  pass "3.P1"
else
  fail "3.P1" "git check-ignore -v 退出码 ${ci_rc}（要求 0），输出: ${ci_out:0:300}"
fi

# --- 3.P2: holdings 合法 YAML ∧ accounts 键存在 ---
if [[ ! -f "$HOLDINGS" ]]; then
  fail "3.P2" "holdings.yaml 不存在: $HOLDINGS"
else
  p2_out="$(python3 - "$HOLDINGS" <<'PYEOF'
import sys, yaml
try:
    data = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
except Exception as e:
    print("PARSE_ERROR:", e)
    sys.exit(3)
if not isinstance(data, dict) or "accounts" not in data:
    sys.exit(1)
sys.exit(0)
PYEOF
)"
  p2_rc=$?
  case $p2_rc in
    0) pass "3.P2" ;;
    1) fail "3.P2" "holdings.yaml 解析成功但缺 accounts 键" ;;
    3) fail "3.P2" "holdings.yaml 不是合法 YAML: ${p2_out:0:300}" ;;
    *) fail "3.P2" "YAML 检查异常 rc=$p2_rc" ;;
  esac
fi

# --- 3.P3: git 追踪文件检索 hkstock-data 命中数 == 0（路径级） ---
tracked="$(git -C "$MARTIN_ROOT" ls-files)"
hits="$(printf '%s\n' "$tracked" | grep -c 'hkstock-data' || true)"
if [[ "$hits" -eq 0 ]]; then
  pass "3.P3"
else
  fail "3.P3" "git 追踪文件中 hkstock-data 命中 $hits 条（要求 0）: $(printf '%s\n' "$tracked" | grep 'hkstock-data' | head -5 | tr '\n' ' ')"
fi

# --- 3.P3b: 内容级敏感字段扫描 == 0（T2 升级：双层断言之内容层，只加强不弱化） ---
# 从真实 holdings.yaml 提取敏感值（positions/watchlist 的 symbol+name、accounts 的 name），
# 在全部 git 追踪文件内容中扫描，要求零命中——持仓内容不入任何入库文件。
# 边界规则：纯数字 symbol 仅在「前邻非 [0-9.] 或行首、且后邻非数字」时判命中——
# 排除行情代码碰撞（探活 URL secids=1.000001）与流水号碰撞（rq-…-000001）这类语义无关数字串；
# 真实泄漏形态（yaml/json/正文）总有引号/空格/冒号等强边界。非数字值按原文子串扫描。
# 元自证（防 vacuous-pass）：先对扫描器跑 4 条合成样例，任一误判即整条 FAIL。
content_scan_rc="$(python3 - "$HOLDINGS" "$MARTIN_ROOT" "$0" <<'PYEOF'
import os, re, subprocess, sys

try:
    import yaml
    data = yaml.safe_load(open(sys.argv[1], encoding="utf-8")) or {}
except Exception as exc:
    print(f"SCAN_ERROR holdings unreadable: {exc}")
    sys.exit(3)

values = set()
for acc in data.get("accounts") or []:
    if isinstance(acc, dict) and acc.get("name"):
        values.add(str(acc["name"]))
    for pos in acc.get("positions") or [] if isinstance(acc, dict) else []:
        if isinstance(pos, dict):
            for f in ("symbol", "name"):
                if pos.get(f):
                    values.add(str(pos[f]))
for w in data.get("watchlist") or []:
    if isinstance(w, dict):
        for f in ("symbol", "name"):
            if w.get(f):
                values.add(str(w[f]))
values.discard("None")

def hit(value, text):
    if value.isdigit():
        return re.search(r"(?:^|[^0-9.\-])" + re.escape(value) + r"(?:$|[^0-9])", text) is not None
    return value in text

# 元自证样例：(value, text, expect_hit)
probes = [
    ("000001", "secids=1.000001&fields=f2", False),
    ("000001", "seed_queue_item rq-2026-000001 queued", False),
    ("000001", "symbol: \"000001\"", True),
    ("贵州茅台", "name: 贵州茅台", True),
]
for v, t, expect in probes:
    if hit(v, t) is not expect:
        print(f"SCAN_ERROR self-probe misjudged: value={v} text={t} expect={expect}")
        sys.exit(4)

tracked = subprocess.run(
    ["git", "-C", sys.argv[2], "ls-files"], capture_output=True, text=True
).stdout.split()
# 自指与 driver 豁免：本测试文件源码内含探针样例字面量（元自证所需），无法自扫；
# tests/ 下其他验收 driver 也合法使用标的代码作测试符号（茅台 600519 是公开 ticker，
# 隐私不变量针对 holdings 数据值而非公开代码）——内容级扫描排除 tests/ 目录，
# 其路径级检查由 3.P3 覆盖（口径同约束 8：driver 排除）。
self_real = os.path.realpath(sys.argv[3])
for path in tracked:
    fp = os.path.join(sys.argv[2], path)
    if os.path.realpath(fp) == self_real:
        continue
    if path.startswith("scripts/hkstock/tests/"):
        continue
    if not os.path.isfile(fp) or os.path.getsize(fp) > 5_000_000:
        continue
    try:
        text = open(fp, encoding="utf-8", errors="ignore").read()
    except OSError:
        continue
    for v in values:
        if hit(v, text):
            print(f"HIT {v} in {path}")
            sys.exit(1)
print("CLEAN")
sys.exit(0)
PYEOF
)"
cs_rc=$?
case $cs_rc in
  0) pass "3.P3b" ;;
  1) fail "3.P3b" "持仓敏感值泄漏入库文件: $(printf '%s\n' "$content_scan_rc" | head -3 | tr '\n' ' ')" ;;
  3) fail "3.P3b" "holdings.yaml 无法读取，内容级扫描未执行: ${content_scan_rc:0:200}" ;;
  4) fail "3.P3b" "扫描器元自证失败（合成样例误判）: ${content_scan_rc:0:200}" ;;
  *) fail "3.P3b" "内容级扫描异常 rc=$cs_rc" ;;
esac

# --- 3.P4: validate_holdings.py CLI 契约（fixture 全部 /tmp 自建） ---
if [[ ! -f "$VALIDATOR" ]]; then
  fail "3.P4" "校验器不存在: $VALIDATOR"
else
  # 合法样例（逐字依 C1 契约构造：accounts[].type ∈ {stock,fund,hk,futures}，currency ∈ {CNY,HKD}，qty>0，cost≥0）
  cat > "$TMPDIR_T1/valid.yaml" <<'YEOF'
accounts:
  - name: t1-accept-fixture
    type: stock
    positions:
      - symbol: "00700"
        name: tencent-fixture
        qty: 100
        cost: 300.0
        currency: HKD
    note: t1 acceptance fixture
watchlist: []
updated_at: "2026-09-08T00:00:00"
YEOF

  # 非法 fixture ×4：type: bond / qty: -1 / currency: USD / 缺 symbol
  cat > "$TMPDIR_T1/bad_type.yaml" <<'YEOF'
accounts:
  - name: bad-type
    type: bond
    positions:
      - symbol: "00700"
        name: x
        qty: 100
        cost: 1
        currency: HKD
watchlist: []
updated_at: "2026-09-08T00:00:00"
YEOF
  cat > "$TMPDIR_T1/bad_qty.yaml" <<'YEOF'
accounts:
  - name: bad-qty
    type: stock
    positions:
      - symbol: "00700"
        name: x
        qty: -1
        cost: 1
        currency: HKD
watchlist: []
updated_at: "2026-09-08T00:00:00"
YEOF
  cat > "$TMPDIR_T1/bad_currency.yaml" <<'YEOF'
accounts:
  - name: bad-currency
    type: stock
    positions:
      - symbol: "00700"
        name: x
        qty: 100
        cost: 1
        currency: USD
watchlist: []
updated_at: "2026-09-08T00:00:00"
YEOF
  cat > "$TMPDIR_T1/missing_symbol.yaml" <<'YEOF'
accounts:
  - name: missing-symbol
    type: stock
    positions:
      - name: x
        qty: 100
        cost: 1
        currency: HKD
watchlist: []
updated_at: "2026-09-08T00:00:00"
YEOF

  # 合法样例：exit 0 ∧ stdout 含 valid
  v_out="$(python3 "$VALIDATOR" --file "$TMPDIR_T1/valid.yaml" 2>/dev/null)"
  v_rc=$?
  if [[ $v_rc -eq 0 && "$v_out" == *valid* ]]; then
    pass "3.P4 valid-exit0"
  else
    fail "3.P4" "合法样例 rc=${v_rc}（要求 0），stdout=[$v_out]（要求含 valid）"
  fi

  # 非法样例 ×4：exit != 0 ∧ stderr 非空（stderr 需指明违规字段——契约字面：stderr 非空为硬断言底线）
  for fx in bad_type bad_qty bad_currency missing_symbol; do
    python3 "$VALIDATOR" --file "$TMPDIR_T1/$fx.yaml" >/dev/null 2>"$TMPDIR_T1/$fx.err"
    e_rc=$?
    e_err="$(cat "$TMPDIR_T1/$fx.err")"
    if [[ $e_rc -ne 0 && -n "$e_err" ]]; then
      pass "3.P4 $fx"
    else
      fail "3.P4" "非法 fixture $fx: rc=${e_rc}（要求非 0），stderr 长度=${#e_err}（要求非空）"
    fi
  done

  # 不存在路径：exit == 2
  m_rc=0
  python3 "$VALIDATOR" --file "$TMPDIR_T1/__no_such_file__.yaml" >/dev/null 2>&1 || m_rc=$?
  if [[ $m_rc -eq 2 ]]; then
    pass "3.P4 missing-file-exit2"
  else
    fail "3.P4" "不存在路径 rc=${m_rc}（要求 2）"
  fi
fi

if [[ $FAIL_COUNT -gt 0 ]]; then
  printf 'RESULT: FAIL=%d\n' "$FAIL_COUNT"
  exit 1
fi
printf 'RESULT: ALL PASS\n'
exit 0
