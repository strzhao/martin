#!/usr/bin/env bash
# awesomecc-probe.sh — awesome-claude-code 投稿通道只读探测（autopilot 渠道①）
# 依据：hesreallyhim/awesome-claude-code 近 24h 是否有 resource 投稿 issue（有=开，无=关）
# 输出语义：flip:OPEN=刚恢复 / flip:CLOSED=刚关闭 / OPEN|CLOSED=没变 / ERROR:*=探测失败
# 红线：本脚本绝不创建/填写/提交任何 issue 或表单，只做只读查询。
set -euo pipefail

REPO="hesreallyhim/awesome-claude-code"
STATE_FILE="${AWESOMECC_STATE_FILE:-${HOME}/.hermes/oss-ops/awesomecc-channel.state}"
WINDOW_HOURS=24

SINCE=$(date -u -v-"${WINDOW_HOURS}"H +%Y-%m-%dT%H:%M:%SZ)

# 只读：窗口内新建 issue（标题带 [Resource] 前缀 或 带 resource-submission 标签）
json=$(gh issue list -R "$REPO" --state all --search "created:>=${SINCE}" --limit 100 \
        --json number,title,labels 2>/dev/null) || { echo "ERROR: gh query failed"; exit 0; }

CURRENT=$(printf '%s' "$json" | /usr/bin/python3 -c '
import json, sys
items = json.load(sys.stdin)
hit = [i for i in items
       if i["title"].startswith("[Resource]")
       or any(l["name"] == "resource-submission" for l in i["labels"])]
print("open" if hit else "closed")
')

PREV=$(tr -d '[:space:]' < "$STATE_FILE" 2>/dev/null || echo open)
case "$PREV" in
  open|closed) ;;                                  # 合法
  *) PREV="$CURRENT" ;;                            # 账本损坏则按无翻转处理
esac

case "${PREV}:${CURRENT}" in
  closed:open)   echo "flip:OPEN" ;;
  open:closed)   echo "flip:CLOSED" ;;
  open:open)     echo "OPEN" ;;
  closed:closed) echo "CLOSED" ;;
esac

printf '%s\n' "$CURRENT" > "$STATE_FILE"
