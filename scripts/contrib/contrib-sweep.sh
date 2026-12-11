#!/bin/bash
# contrib-sweep.sh — contrib-watch L2 每日对账（hermes cron --no-agent；stdout 送达微信 origin，空输出=静默）
# 职责：48h 搁置/过期清理、tunnel 超期审计、待审批补推、预算对账。
set -uo pipefail

MARTIN="$HOME/workspace/martin"
cd "$MARTIN" || exit 0
RQ="$MARTIN/scripts/contrib/rq.sh"
NOTIFY="$MARTIN/scripts/contrib/notify.sh"

swept="$("$RQ" sweep 2>/dev/null || true)"

# 晨间补推（token 新鲜窗口；已推成功的项由 notify 内部去重跳过）
if ls "$MARTIN/contrib-data/pending/"*.md >/dev/null 2>&1; then
  "$NOTIFY" approve --all >/dev/null 2>&1 || true
fi

pending="$("$RQ" list --state awaiting-approval --oneline 2>/dev/null || true)"
budget="$("$RQ" budget status 2>/dev/null || true)"
queue_n="$("$RQ" list --state queued --oneline 2>/dev/null | wc -l | tr -d ' ')"

if [[ -n "$swept" || -n "$pending" ]]; then
  printf '🟢 contrib 对账 %s\n搁置/过期/审计: %s\n待审: %s\n队列存货: %s 项 | 深检预算: %s\n' \
    "$(date +%F)" "${swept:-无}" "${pending:-无}" "${queue_n:-0}" "${budget:-n/a}"
fi
exit 0
