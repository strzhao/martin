#!/usr/bin/env zsh
# contrib 岗哨·纯观测模式：拉新 issue（全量），按新域口径（operator §3.1 现行域表）逐条打标，记录到达与拟看见时间。
# 零判断零动作零推送——只产数据。唤醒判定不做（观测期），班次照旧整点跑。
# 判据真源 = deploy/contrib-operator/SKILL.md §3.1（改域表时本脚本 §DOMAINS 与 §PATHS 需同步——观测期已知约束，先跑数据）

CONTRIB="$HOME/workspace/martin/contrib-data"
SENTRY_DIR="$CONTRIB/sentry"
STATE="$SENTRY_DIR/state.json"
LOG="$SENTRY_DIR/arrivals.jsonl"
mkdir -p "$SENTRY_DIR"

NOW_EPOCH=$(date +%s)
NOW_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)

# --- 游标（首启只定位不回灌，对齐 mail_gate 先例）---
if [[ ! -f "$STATE" ]]; then
  LAST_CREATE=$(gh api "repos/NousResearch/hermes-agent/issues?state=open&per_page=1" --jq '.[0].created_at' 2>/dev/null)
  [[ -z "$LAST_CREATE" ]] && { echo "gh fetch failed"; exit 1; }
  echo "{\"since\":\"$LAST_CREATE\",\"last_issue\":$(gh api "repos/NousResearch/hermes-agent/issues?state=open&per_page=1" --jq '.[0].number')}" > "$STATE"
  echo "first-run: cursor at $LAST_CREATE, no backfill"; exit 0
fi

SINCE=$(python3 -c "import json;print(json.load(open('$STATE'))['since'])")
LAST_ISSUE=$(python3 -c "import json;print(json.load(open('$STATE'))['last_issue'])")

# --- 拉新 issue（全量，不做域关键词预筛——预筛会漏「zai overlay 吞配置」这类非关键词字面命中）---
gh api -X GET "repos/NousResearch/hermes-agent/issues" \
  -f state=open -f since="$SINCE" -f per_page=100 \
  --jq '.[] | select(has("pull_request")|not) | {n:.number,c:.created_at,t:.title}' > "$SENTRY_DIR/.batch.json" 2>/dev/null || { echo "gh fetch failed"; exit 1; }

COUNT=$(python3 -c "
import json
items=[json.loads(l) for l in open('$SENTRY_DIR/.batch.json')]
new=[i for i in items if i['n']>$LAST_ISSUE]
print(len(new))")

if [[ "$COUNT" -eq 0 ]]; then echo "$NOW_ISO no-new (cursor $SINCE)" >> "$SENTRY_DIR/pulse.log"; exit 0; fi

# --- 新域口径打标（operator §3.1 现行版：核心链路含 provider/model 配置链、§3.5 取证面）---
# 打标是近似的（标题词面），仅供观测统计；真判定永远归班次 AI —— 脚本不做判断
python3 - "$NOW_ISO" <<'PYEOF'
import json, sys, pathlib
now_iso = sys.argv[1]
items = [json.loads(l) for l in open(f"{__import__('os').path.expanduser('~')}/workspace/martin/contrib-data/sentry/.batch.json")]
state = json.load(open(f"{__import__('os').path.expanduser('~')}/workspace/martin/contrib-data/sentry/state.json"))
last = state['last_issue']
new = [i for i in items if i['n'] > last]

# §3.1 核心链路域——词面近似打标，仅观测统计用（真判定归班次 AI）
CORE_PATTERNS = {
  'kanban': ['kanban', 'board', 'dispatcher', 'worker'],
  'gateway-weixin': ['weixin', 'wechat', 'gateway', 'message', 'delivery', 'subscription'],
  'cron-scheduler': ['cron', 'schedule', 'scheduler', 'delivery'],
  'state-db': ['state.db', 'session', 'sqlite', 'fts'],
  'compression': ['compress', 'context window', 'token limit'],
  'memory': ['memory', 'remember', 'recall'],
  'provider-config': ['provider', 'model', 'base_url', 'api key', 'fallback', 'billing', 'quota', 'glm', 'zai', 'bigmodel', 'kimi', 'deepseek', 'anthropic', 'openai', 'ollama'],
  'agent-loop': ['interrupt', 'steer', 'turn', 'agent loop', 'prompt'],
}
def guess_domain(title):
    tl = title.lower()
    hits = [dom for dom, kws in CORE_PATTERNS.items() if any(k in tl for k in kws)]
    return hits[0] if len(hits) == 1 else ('+'.join(hits) if hits else 'out-of-domain')

log = pathlib.Path(f"{__import__('os').path.expanduser('~')}/workspace/martin/contrib-data/sentry/arrivals.jsonl")
with log.open('a') as f:
    for i in sorted(new, key=lambda x: x['n']):
        # 拟看见时间 = 下一个整点 :02（operator 班次）；实际看见由班次记录，此处为上限
        import datetime
        created = datetime.datetime.fromisoformat(i['c'].replace('Z','+00:00'))
        nxt = (created + datetime.timedelta(hours=1)).replace(minute=2, second=0, microsecond=0)
        lag_min = round((nxt - created).total_seconds()/60)
        f.write(json.dumps({
            'n': i['n'], 'created': i['c'], 'seen_by_shift_upper_bound': nxt.isoformat(),
            'shift_lag_minutes_upper_bound': lag_min,
            'domain_guess': guess_domain(i['t']), 'title': i['t'][:120]
        }, ensure_ascii=False) + '\n')

new_state = {'since': max(i['c'] for i in new), 'last_issue': max(i['n'] for i in new)}
pathlib.Path(f"{__import__('os').path.expanduser('~')}/workspace/martin/contrib-data/sentry/state.json").write_text(json.dumps(new_state))
in_domain = sum(1 for i in new if guess_domain(i['t']) != 'out-of-domain')
print(f"{now_iso} new={len(new)} in-domain-guess={in_domain} last=#{new_state['last_issue']}")
PYEOF
echo "$NOW_ISO new=$COUNT" >> "$SENTRY_DIR/pulse.log"
