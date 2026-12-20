#!/usr/bin/env bash
# contrib-operator 班次空班守卫（monitor_script，2026-11-06 上线）
# 语义：输出恒定 "none" → 框架 hash 抑制不唤 agent（cron/monitor.py）；输出变化 → 唤醒并注入 diff 上下文。
# 检查（全零 LLM，按优先级短路）：
#   ① ops-journal 末行 <60min = 上一班未收口 → 续命班（尾行 python3 utf-8 容错读取 + "| panel-truth */5"
#      岗哨行排除；s0525 班实证：非法 UTF-8 行致 BSD grep 假阴/cut 炸管道，真根因=bash3.2 heredoc
#      变量展开紧邻全角标点吞多字节字节，append 脚本一律花括号展开）
#   ② rq.sh list 活跃项（awaiting-approval/approved/pending）
#   ③ contrib 板 triage/ready 列非空（operator 收件箱；patrol unblock 后的到期 watch 也落 ready，同被此条覆盖）
#   ④ [watch] 卡到期（list 行内 due YYYY-MM-DD ≤ 今天；patrol 之外的冗余第三道）
#   ⑤ 上游新件窗口（2026-11-18 19:00 班 [fix]：12:02 班被 no_change 抑制，#157202-#157366 165 件盲 9h——
#      ①-④ 全是内部待办传感器、上游窗零覆盖；gh search items[0].number > sentry/gh-latest-seen 即触发；
#      班次 worker 消化窗口后用 `shift-gate.sh advance-gh <N>` 拨游标（sentry-monitor 同款拨号面）
#   ⑥ 盲卡传感器（2026-11-19 [fix]，t_2183ea24 盲 7 天）：停放 [watch] 卡携 watch-due token 但零
#      合法窗（建卡 worker 漏落真机器行/只落协议散文模板）⇒ 巡检器永不能唤醒的死卡。只报数不唤醒，
#      班次补真机器行；读失败 fail-open 静默
#   ⑦ provider 注册表漂移传感器（2026-12-20 19:00 班 [fix] t_36c44b73，12-20 quota-storm 实证）：
#      ~/.hermes/config.yaml + ~/.hermes/profiles/*/config.yaml 的 model.provider /
#      fallback_providers[].provider 指向 providers: 注册表外的名字 ⇒ 认证解析失败静默降级
#      fallback（12-20 风暴根因之一，36h ~2023 run rate_limited；wx-echo 漂移同日活体）。
#      违例 config 数>0 即唤醒；读失败/形状不符/无 registry 均 fail-open 跳过（已文档化
#      窄形状盲区：fallback 多行映射形/成员缩进≠2/点号名/flow 列表静默跳过，无假阳）
# stall 兜底：同一 run 理由连续 GATE_STALL_TICKS 次评估不变 → 追加 -stall 后缀强制唤醒一次
#   （输出串变化 → hash 变化 → 必唤醒；防 operator 跑过但没清掉状态时永久静默）。
# 回退：`hermes cron edit 3e5c6e23e260 --monitor-script ""` 即回纯计划班次（上线时已演练一次）。
# 真源 = ~/workspace/martin/scripts/contrib/shift-gate.sh；部署副本 = ~/.hermes/scripts/shift-gate.sh（/usr/bin/diff 自证，
# 勿用 PATH diff——OpenHarmony toolchain 遮蔽，恒 rc=0 假绿）。
set -uo pipefail
MARTIN="$HOME/workspace/martin"
CONTRIB="$MARTIN/contrib-data"
GATE_STATE="$CONTRIB/sentry/gate_state.json"
STALL_TICKS=${GATE_STALL_TICKS:-3}
mkdir -p "$CONTRIB/sentry"

# advance-gh <N>：班次 worker 消化窗口后拨上游游标（sentry-monitor 拨号面同款语义）。
# 分派在最前：拨号路径不跑传感器面（零 gh 调用、零状态写入）。
if [[ "${1:-}" == "advance-gh" ]]; then
  N="${2:-}"
  if [[ ! "$N" =~ ^[0-9]+$ ]]; then
    echo "usage: shift-gate.sh advance-gh <issue-number>" >&2
    exit 2
  fi
  echo "$N" > "$CONTRIB/sentry/gh-latest-seen"
  echo "gh-latest-seen=$N"
  exit 0
fi

run_reason=""

# ① journal 末行时刻（四栏契约：| 时刻 | 决策 | 对象 | 理由 |）
JOURNAL="$CONTRIB/ops-journal.md"
if [[ -f "$JOURNAL" ]]; then
  # 长中文行上 BSD grep/cut 双缺陷（s0525 班实证：grep 部分行假阴 + cut Illegal byte sequence
  # → LAST_TS 恒空 → 守卫①聋）。尾行时刻读取走 python3（utf-8 replace，行首模式在安全区）。
  # x 形时刻（HH:Mx，历史遗留 2387 行）上界归一 [0-5]x→…x9（t_a49fa51e 班实证：裸 \d{2}:\d{2}
  # 对 09:0x 假阴 → 续命信号丢失；上界归一零漏报、至多 9min 假阳续命，无害方向）。
  # panel-truth */5 岗哨班每 5 分钟自记一行——续命语义只认 operator 班活动，岗哨行排除（s0525 班实证）。
  LAST_TS=$(python3 -c 'import re,sys
rows=[l for l in open(sys.argv[1],encoding="utf-8",errors="replace") if re.match(r"^\| 20\d{2}-\d{2}-\d{2} ",l) and "| panel-truth */5" not in l]
m=re.match(r"^\| (\d{4}-\d{2}-\d{2} \d{2}:(\d{2}|[0-5]x)) \|",rows[-1]) if rows else None
ts=m.group(1) if m else ""
if ts.endswith("x"): ts=ts[:-1]+"9"
print(ts)' "$JOURNAL" 2>/dev/null)
  if [[ -n "$LAST_TS" ]]; then
    TS_EPOCH=$(date -j -f "%Y-%m-%d %H:%M" "$LAST_TS" +%s 2>/dev/null || echo 0)
    AGE=$(( $(date +%s) - TS_EPOCH ))
    if (( TS_EPOCH > 0 && AGE >= 0 && AGE < 3600 )); then
      run_reason="run: journal_tail_recent 上一班 60min 内有活动→开班自读 journal 尾行判续命"
    fi
  fi
fi

# ② rq 队列活跃项
if [[ -z "$run_reason" ]]; then
  # rq 活跃计数排除 release-gate 项（s0630 班实证：flashcards 发版项 approved 态挂 7 天恒触发
  # 假唤醒——该项归 flashcards 域、批准后业务已链式提审，rq 行态推进也不归 contrib 域管）。
  # 并排除 approved+own-PR 人工门项（s1214 班实证：139062 PR-create 三班全拒后 approved 态挂
  # 人工门卡 t_16823d38，班次轮询按卡面纪律勿打墙、无法推进 ⇒ rq_active 恒 1 连环假唤醒；
  # 执行由 watch 卡 due 唤醒承接，rq.sh sweep 48h TTL 兜底防滞留）。
  RQ_N=$(bash "$MARTIN/scripts/contrib/rq.sh" list 2>/dev/null | python3 -c "
import json,sys
try:
    d = json.load(sys.stdin)
except Exception:
    print(0); sys.exit()
print(sum(1 for r in d if r.get('state') in ('awaiting-approval','approved','pending') and r.get('disposition') != 'release-gate' and not (r.get('state') == 'approved' and r.get('disposition') == 'own-PR')))" 2>/dev/null || echo 0)
  if (( RQ_N > 0 )); then run_reason="run: rq_active=${RQ_N}"; fi
fi

# ③④ 看板（triage/ready 列 + 到期 due）
if [[ -z "$run_reason" ]]; then
  KB=$(env -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_API_KEY -u ANTHROPIC_BASE_URL hermes kanban --board contrib list 2>/dev/null || true)
  # s434 2026-12-07 [fix]：gate③ 只认 contrib 域车道（contrib/contrib-operator/contrib-watch）——
  # life 域点评串行卡常驻本板 ready 列（福宴卡 t_6ac7d306 在 contrib 板 run 9955 跑完的先例：
  # 外域卡由其自身调度消化，无需 operator 唤醒），无 assignee 过滤时每次空班误唤 operator
  # （本班实证：board_triage_ready=1 全由 life 卡 t_24acbed4 贡献，守卫空班误唤一轮）。
  # gate④ 的 due 扫描保持不过滤 assignee——contrib 域 watch 卡 assignee 可为任意车道
  # （t_df3e1d24/t_6419011b = default 实例，过滤会造 due 盲区）。
  TRI=$(printf '%s\n' "$KB" | LC_ALL=C grep -cE ' t_[0-9a-f]{8,}  (triage|ready) +contrib(-operator|-watch)? ' || true)
  if (( TRI > 0 )); then
    run_reason="run: board_triage_ready=${TRI}"
  else
    TODAY="${STUB_DATE_TODAY:-$(date +%Y-%m-%d)}"  # 单测时钟 seam（shift-gate.sh unit 传 STUB_DATE_TODAY；11-08 班实证活钟耦合致 gate④ 夹具日期炸弹恒红）
    # LC_ALL=C：看板列表行含中文标题时 BSD cut 会 Illegal byte sequence 弃行（s0525 班实证）
    # due 提取限定活跃态行（s0630 班实证：done 卡历史 due 标记——t_fe25a004 due 2026-09-26——
    # 恒触发 watch_due 假唤醒；live = scheduled/blocked/ready/running）
    DUE=$(printf '%s\n' "$KB" | LC_ALL=C grep -E 't_[0-9a-f]+  (scheduled|blocked|ready|running) ' | LC_ALL=C grep -oE 'due 20[0-9]{2}-[0-9]{2}-[0-9]{2}' | LC_ALL=C cut -d' ' -f2 | sort | while read -r d; do d_n=${d//-/}; t_n=${TODAY//-/}; (( d_n <= t_n )) && { echo "$d"; break; }; done)
    if [[ -n "$DUE" ]]; then run_reason="run: watch_due=${DUE}"; fi
  fi
fi

# ⑤ 上游新件窗口（[fix] t_f4fc6765，2026-11-18 19:00 班：12:02 班 no_change 抑制 165 件窗 9h）
if [[ -z "$run_reason" ]]; then
  # 11-21 s295 班实证：`is:issue is:pr` 组合限定词在 GitHub search 里只返 PR（113 条 issue 全被
  # 漏掉，窗 158196..158457 issue 轨盲 26h）——bare repo 查询才是混合前沿（issue+PR 按创建序混排）。
  GH_LATEST=$("${GH_BIN:-gh}" api -X GET search/issues -f "q=repo:NousResearch/hermes-agent" -f sort=created -f order=desc -f per_page=1 --jq '.items[0].number' 2>/dev/null || true)
  CURSOR_FILE="$CONTRIB/sentry/gh-latest-seen"
  if [[ "$GH_LATEST" =~ ^[0-9]+$ ]]; then
    SEEN=$(cat "$CURSOR_FILE" 2>/dev/null || true)
    [[ "$SEEN" =~ ^[0-9]+$ ]] || SEEN=0
    if (( GH_LATEST > SEEN )); then
      run_reason="run: gh_new_window=${GH_LATEST} vs seen=${SEEN} 上游有未分诊新件窗"
    fi
  fi
fi

# ⑥ 盲卡传感器（2026-11-19 [fix]，t_2183ea24 盲 7 天实证）：停放的 [watch] 卡携带 watch-due
#    token 但零合法 YYYY-MM-DD 窗（典型 = 建卡 worker 只把「写机器行」写进收官协议散文——
#    模板行 Y=0x59 被形状守卫拒判）⇒ 无唤醒契约、永不被巡检器唤醒。读面与 watch-due-patrol
#    READ_SQL 同款双域口径；只报数不唤醒（补真机器行动作归班次 agent）；读失败 fail-open 静默。
if [[ -z "$run_reason" ]]; then
  BLIND=$(python3 - <<'PYEOF'
import sqlite3, os
home = os.path.expanduser("~")
dbs = [os.path.join(home, ".hermes", "kanban", "boards", "contrib", "kanban.db"),
       os.path.join(home, ".hermes", "kanban.db")]
blind = set()
for db in dbs:
    if not os.path.exists(db) or os.path.getsize(db) == 0:
        continue
    try:
        con = sqlite3.connect(f"file:{db}?mode=rw", uri=True)
        con.execute("PRAGMA query_only=ON")
        rows = con.execute("""
          with w as (
            select t.id as id,
                   substr(trim(replace(t.body,char(13),'')), instr(trim(replace(t.body,char(13),'')),'watch-due:')+11, 10) as due
            from tasks t
            where t.status in ('scheduled','blocked') and t.body like '%watch-due:%'
            union all
            select c.task_id as id,
                   substr(trim(replace(c.body,char(13),'')), instr(trim(replace(c.body,char(13),'')),'watch-due:')+11, 10) as due
            from task_comments c join tasks t on t.id = c.task_id
            where t.status in ('scheduled','blocked') and c.body like '%watch-due:%'
          )
          select id, max(case when due glob '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' then due end)
          from w group by id
        """).fetchall()
        con.close()
        for id_, valid in rows:
            if valid is None:
                blind.add(id_)
    except Exception:
        pass
print(len(blind))
PYEOF
) 2>/dev/null || BLIND=0
  [[ "$BLIND" =~ ^[0-9]+$ ]] || BLIND=0
  if (( BLIND > 0 )); then
    run_reason="run: watch_blind_parked=${BLIND} 停放卡携 watch-due token 但零合法窗——班次补真机器行"
  fi
fi

# ⑦ provider 注册表漂移传感器（2026-12-20 19:00 班 [fix] t_36c44b73，12-20 quota-storm 实证）：
#    config 家族的 model.provider / 顶层 fallback_providers[].provider 指向 providers: 注册表外
#    的名字 = 认证解析失败静默降级 fallback（12-20 风暴根因之一：glm-flash-string 定义缺失；
#    wx-echo 漂移同日活体实例）。违例 config 数 >0 即唤醒（只报数，对齐修复归班次）；
#    解析用纯 stdlib 行扫描（块式 YAML 窄形状：顶层键缩进 0 / 成员缩进 2 / 列表项 "- provider:"），
#    不依赖 PyYAML——沙箱 HOME 隔离下 user site-packages 不可用（2026-12-20 班沙箱实证），
#    launchd 极简 PATH 同免疫；无 registry / 读失败 / 形状不符的文件 fail-open 跳过。
if [[ -z "$run_reason" ]]; then
  DRIFT=$(python3 - <<'PYEOF'
import glob, os, re
home = os.path.expanduser("~")
paths = [os.path.join(home, ".hermes", "config.yaml")]
paths += sorted(glob.glob(os.path.join(home, ".hermes", "profiles", "*", "config.yaml")))
TOP_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(?:\s*(.*))?$")
def _clean(v):
    v = v.split(" #", 1)[0].strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        v = v[1:-1]
    return v
def scan(p):
    """→ (registry set, model_provider str, fb list)；形状不符/读失败返回 None（fail-open 跳过）"""
    reg, model_prov, fb = set(), "", []
    block = None
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.rstrip("\n")
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                top = TOP_RE.match(line)
                if top and not line[0].isspace():
                    block = top.group(1)
                    if block == "providers":
                        reg = set()
                    continue
                indent = len(line) - len(line.lstrip(" "))
                body = line.strip()
                if block == "providers" and indent == 2 and body.endswith(":"):
                    name = _clean(body[:-1])
                    if re.fullmatch(r"[A-Za-z0-9_-]+", name):
                        reg.add(name)
                elif block == "model" and indent == 2 and body.startswith("provider:"):
                    model_prov = _clean(body[len("provider:"):])
                elif block == "fallback_providers" and body.startswith("- provider:"):
                    fb.append(_clean(body[len("- provider:"):]))
    except Exception:
        return None
    return (reg, model_prov, fb)
bad = 0
for p in paths:
    if not os.path.isfile(p) or os.path.getsize(p) == 0:
        continue
    parsed = scan(p)
    if parsed is None:
        continue
    reg, model_prov, fb = parsed
    if not reg:
        continue
    hit = False
    if model_prov and model_prov not in reg:
        hit = True
    if not hit and any(name and name not in reg for name in fb):
        hit = True
    if hit:
        bad += 1
print(bad)
PYEOF
) 2>/dev/null || DRIFT=0
  [[ "$DRIFT" =~ ^[0-9]+$ ]] || DRIFT=0
  if (( DRIFT > 0 )); then
    run_reason="run: provider_registry_drift=${DRIFT} config 指针脱离 providers 注册表——班次对齐修复"
  fi
fi

# stall 兜底（状态文件记录上次输出与连续计数）
OUT="none"
[[ -n "$run_reason" ]] && OUT="$run_reason"
STATE_N=0; STATE_OUT=""
if [[ -f "$GATE_STATE" ]]; then
  STATE_JSON=$(python3 -c "import json;s=json.load(open('$GATE_STATE'));print(s.get('n',0));print(s.get('out',''))" 2>/dev/null || true)
  STATE_N=$(printf '%s\n' "$STATE_JSON" | sed -n 1p)
  STATE_OUT=$(printf '%s\n' "$STATE_JSON" | sed -n 2p)
  STATE_N=${STATE_N:-0}
fi
if [[ "$OUT" == "none" ]]; then
  python3 -c "import json;json.dump({'n':0,'out':'none'},open('$GATE_STATE','w'))" 2>/dev/null
elif [[ -n "$STATE_OUT" && "$OUT" == "$STATE_OUT" ]]; then
  N=$(( STATE_N + 1 ))
  if (( N >= STALL_TICKS )); then
    OUT="${OUT} -stall${N}"
    N=0
  fi
  python3 -c "import json;json.dump({'n':$N,'out':'''$OUT'''},open('$GATE_STATE','w'))" 2>/dev/null
else
  python3 -c "import json;json.dump({'n':1,'out':'''$OUT'''},open('$GATE_STATE','w'))" 2>/dev/null
fi

echo "$OUT"
exit 0
