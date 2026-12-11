#!/usr/bin/env bash
# contrib 岗哨 monitor v3（2026-12-07 盲区修复）——只报事实 + 批量阈值 + 最长延迟保证。
# 解释器注（2026-11-06 21:1x 班实证）：cron 框架对 .sh 硬编码 bash（cron/scheduler_script.py
# `_script_argv`：.sh/.bash → bash，shebang 刻意不认），本脚本必须保持 bash 兼容——
# 禁 zsh-only 语法（print builtin 等），行尾续行只允许单反斜杠。
# v3 修复注（2026-12-07 07:0x 班实证）：v2 分页走 search/issues 窗口查询——GitHub search
# 索引对「新创建」面存在回填滞后带（实测：created:>= 宽窗漏 40/43 辆、同型查询吐缓存、
# max-number 探针也滞后），且 is:issue 过滤叠加索引滞后时游标前的段可整带漏辆。
# 感知来源换 repo issues LIST 端点（权威、实时、不走 search 索引）：客户端过滤
# pull_request 键保 issue-only 契约不变；REACHED 判定按未过滤页最老编号算
# （防整页全 PR 时误判到达），PAIRS 仍只落 issue 行，下游 python 契约不变。
# 背景：farm 生态新 issue 接近恒在（实测 ~29 条/天），v1 每有新 issue 即唤醒一次 agent（每次 ~152K input）。
# v2 语义：新 issue 数 < BATCH 且最老一条等待 < MAX_AGE_MIN 分钟 → 输出恒定 "none"
#         （框架 cron/monitor.py 对 monitor 输出做 hash，不变 → 静默抑制 agent，零 LLM 成本）；
#         攒够 BATCH 条 或 最老条等待 ≥ MAX_AGE_MIN → 输出 nums 唤醒（一次带全批，agent 逐条分诊）。
# stall 兜底：同一批 nums 唤醒后 STALL_MIN 分钟仍未推进（agent 没跑 sentry-advance）→
#         输出 stall_escalation 强制再唤一次（输出串不同 → hash 变化 → 必唤醒），并重置计时。
# 游标推进契约不变：只有 agent 跑 sentry-advance.sh 才推进；首启只定位不回灌；cursor_behind 语义不变。
# 阈值可用环境变量覆盖（测试用）：SENTRY_BATCH / SENTRY_MAX_AGE_MIN / SENTRY_STALL_MIN
CONTRIB="$HOME/workspace/martin/contrib-data"
CURSOR="$CONTRIB/sentry/cursor.json"
WAKE_STATE="$CONTRIB/sentry/last_wake.json"
BATCH=${SENTRY_BATCH:-5}
MAX_AGE_MIN=${SENTRY_MAX_AGE_MIN:-120}
STALL_MIN=${SENTRY_STALL_MIN:-240}
mkdir -p "$CONTRIB/sentry"

# 首启只定位不回灌（v3：LIST 端点；init 语义=从当下起算，含 PR 编号更不易漏）
if [[ ! -f "$CURSOR" ]]; then
  LAST=$(gh api -X GET "repos/NousResearch/hermes-agent/issues?state=open&sort=created&direction=desc&per_page=1" --jq '.[0].number' 2>/dev/null)
  [[ -z "$LAST" ]] && exit 1
  echo "{\"last_issue\":$LAST}" > "$CURSOR"
  echo "none (cursor init #$LAST)"
  exit 0
fi

LAST=$(python3 -c "import json;print(json.load(open('$CURSOR'))['last_issue'])")
PAIRS_FILE=$(mktemp /tmp/sentry-pairs.XXXXXX)
REACHED=0
for p in 1 2 3 4 5; do
  sleep 2  # 温和间隔
  PAGE_RAW=$(gh api -X GET "repos/NousResearch/hermes-agent/issues?state=open&sort=created&direction=desc&per_page=100&page=$p" \
    --jq '[.[] | {n:.number, c:.created_at, pr:(.pull_request != null)}]' 2>/dev/null) || { rm -f "$PAIRS_FILE"; exit 1; }
  COUNT=$(python3 -c "import json;print(len(json.loads('''$PAGE_RAW''')))")
  if [[ "$COUNT" -eq 0 ]]; then REACHED=1; break; fi
  python3 -c "import json;[print(json.dumps({'n':x['n'],'c':x['c']})) for x in json.loads('''$PAGE_RAW''') if not x['pr']]" >> "$PAIRS_FILE"
  MIN_IN_PAGE=$(python3 -c "import json;print(min(x['n'] for x in json.loads('''$PAGE_RAW''')))")
  if (( MIN_IN_PAGE <= LAST )); then REACHED=1; break; fi
done

if (( ! REACHED )); then
  rm -f "$PAIRS_FILE"
  echo "cursor_behind: 游标 #${LAST} 落后超 5 页(500 open)仍未追平——人工排查为何落后，勿盲目推进"
  exit 0
fi

# 批量判定 + stall 兜底（单进程 python 内完成，输出恒一行）
NOW_EPOCH=$(date +%s)
FINAL=$(python3 - "$PAIRS_FILE" "$LAST" "$NOW_EPOCH" "$WAKE_STATE" "$BATCH" "$MAX_AGE_MIN" "$STALL_MIN" <<'PYEOF'
import json, sys, os, calendar, time
pairs_path, last, now = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
wake_path, batch, max_age, stall_min = sys.argv[4], int(sys.argv[5]), int(sys.argv[6]), int(sys.argv[7])
pairs = []
with open(pairs_path) as f:
    for line in f:
        line = line.strip()
        if line:
            pairs.append(json.loads(line))
new = sorted((x['n'], x['c']) for x in pairs if x['n'] > last)
if not new:
    print('none'); sys.exit(0)
oldest = min(calendar.timegm(time.strptime(c, '%Y-%m-%dT%H:%M:%SZ')) for _, c in new)
age_min = int((now - oldest) / 60)
nums = sorted(n for n, _ in new)
if len(nums) < batch and age_min < max_age:
    print('none'); sys.exit(0)  # 攒批窗口内：输出恒 none，框架 hash 抑制
state = None
try:
    state = json.load(open(wake_path))
except Exception:
    state = None
if state and state.get('nums') == nums and now - state.get('ts', 0) >= stall_min * 60:
    json.dump({'nums': nums, 'ts': now}, open(wake_path, 'w'))
    print(f"stall_escalation: 同一批 nums 已于 {time.strftime('%Y-%m-%d %H:%M', time.localtime(state.get('ts', now)))} 唤醒过且仍未推进——检查上一 fire 是否跑了 sentry-advance.sh；pending={len(nums)} nums={nums}")
    sys.exit(0)
json.dump({'nums': nums, 'ts': now}, open(wake_path, 'w'))
print(f"new_issues={len(nums)} nums={nums} oldest_wait={age_min}min (batch>= {batch} 条或最老 >= {max_age} 分钟即唤醒)")
PYEOF
)
PYEXIT=$?
rm -f "$PAIRS_FILE"
[[ $PYEXIT -ne 0 ]] && exit 1
printf '%s\n' "$FINAL"
