#!/usr/bin/env bash
# =============================================================================
# install.sh — statusline-sage 一键安装器（支持 Claude Code / Antigravity CLI）
# -----------------------------------------------------------------------------
# 做三件事：
#   1. 检查依赖（bash / jq / git / curl）
#   2. 复制 statusline-sage.sh 到目标 CLI 目录并赋可执行权限
#   3. 在对应 settings.json 写入 statusLine 配置（自动备份原文件）
# 特性：幂等可重复运行；不动旧的 statusline-*.sh 脚本，仅切换引用。
# 兼容：macOS bash 3.2
# 用法：
#   bash install.sh                # 自动检测已安装的 CLI（Claude Code / Antigravity）
#   bash install.sh --antigravity  # 仅安装到 Antigravity CLI（别名 --agy）
#   bash install.sh --claude       # 仅安装到 Claude Code
#   bash install.sh --all          # 同时安装到 Claude Code 与 Antigravity CLI
# =============================================================================
set -euo pipefail

_SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SCRIPT_SRC="$_SRC_DIR/statusline-sage.sh"
_CLAUDE_DIR="${HOME}/.claude"
_AGY_DIR="${HOME}/.gemini/antigravity-cli"

# 用 sage 色彩做提示（与 statusline 一致）
_green()  { printf '\033[38;2;58;125;104m%s\033[0m' "$1"; }
_amber()  { printf '\033[38;2;212;146;10m%s\033[0m' "$1"; }
_smoke()  { printf '\033[38;2;143;143;141m%s\033[0m' "$1"; }

_usage() {
  cat <<'EOF'
用法: bash install.sh [--claude | --antigravity | --agy | --all]

选项:
  (无参数)        自动检测本机已安装的 CLI（~/.claude、~/.gemini/antigravity-cli）
  --antigravity   仅安装到 Antigravity CLI（~/.gemini/antigravity-cli）
  --agy           --antigravity 的简写
  --claude        仅安装到 Claude Code（~/.claude）
  --all           同时安装到 Claude Code 与 Antigravity CLI
  -h, --help      显示此帮助
EOF
}

_MODE="auto"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --claude)              _MODE="claude" ;;
    --antigravity|--agy)   _MODE="antigravity" ;;
    --all)                 _MODE="all" ;;
    -h|--help)             _usage; exit 0 ;;
    *)
      echo "$(_amber '✗ 未知参数'): $1" >&2
      _usage >&2
      exit 1 ;;
  esac
  shift
done

_WANT_CLAUDE=0
_WANT_AGY=0
case "$_MODE" in
  claude)      _WANT_CLAUDE=1 ;;
  antigravity) _WANT_AGY=1 ;;
  all)         _WANT_CLAUDE=1; _WANT_AGY=1 ;;
  auto)
    [ -d "$_CLAUDE_DIR" ] && _WANT_CLAUDE=1
    [ -d "$_AGY_DIR" ]    && _WANT_AGY=1
    # 两个目录都不存在时保持向后兼容，默认装到 Claude Code
    if [ "$_WANT_CLAUDE" -eq 0 ] && [ "$_WANT_AGY" -eq 0 ]; then
      _WANT_CLAUDE=1
    fi ;;
esac

echo "$(_green '▸ statusline-sage 安装器')"

# ---------- 1. 依赖检查 ----------
echo "$(_smoke '▸ 检查依赖...')"
_missing=()
for _dep in bash jq git curl; do
  command -v "$_dep" >/dev/null 2>&1 || _missing+=("$_dep")
done
if [ "${#_missing[@]}" -gt 0 ]; then
  echo "$(_amber '✗ 缺少依赖'): ${_missing[*]}"
  echo "  macOS 安装: brew install ${_missing[*]}"
  exit 1
fi
echo "  $(_green '✓') 依赖齐全 (bash/jq/git/curl)"
[ -f "$_SCRIPT_SRC" ] || { echo "$(_amber '✗ 找不到') $_SCRIPT_SRC"; exit 1; }

# ---------- 2 & 3. 通用安装函数 ----------
_install_target() {
  local label="$1"
  local target_dir="$2"
  local settings_file="$3"
  local with_enabled="$4"
  local dest="${target_dir}/statusline-sage.sh"

  echo ""
  echo "$(_green "▸ [$label]")"
  echo "$(_smoke '  安装脚本 → ')$dest"
  mkdir -p "$target_dir"
  cp -f "$_SCRIPT_SRC" "$dest"
  chmod +x "$dest"
  echo "  $(_green '✓') 已安装"

  echo "$(_smoke '  配置 ')$settings_file"
  [ -f "$settings_file" ] || printf '{}\n' > "$settings_file"

  local backup="${settings_file}.bak.$(date +%Y%m%d%H%M%S)"
  cp -f "$settings_file" "$backup"
  echo "  $(_smoke '备份') → $backup"

  local cmd="bash $dest"
  local tmp; tmp="$(mktemp)"
  local jq_expr='.statusLine = {"type":"command","command":$cmd,"padding":0}'
  if [ "$with_enabled" = "1" ]; then
    jq_expr='.statusLine = {"type":"command","command":$cmd,"padding":0,"enabled":true}'
  fi

  if jq --arg cmd "$cmd" "$jq_expr" "$settings_file" > "$tmp" 2>/dev/null; then
    mv -f "$tmp" "$settings_file"
  else
    rm -f "$tmp"
    echo "  $(_amber '✗ 写入 settings.json 失败，请检查 JSON 格式')"
    exit 1
  fi
  echo "  $(_green '✓') statusLine.command = $cmd"
}

if [ "$_WANT_CLAUDE" -eq 1 ]; then
  _install_target "Claude Code" "$_CLAUDE_DIR" "${_CLAUDE_DIR}/settings.json" "0"
fi

if [ "$_WANT_AGY" -eq 1 ]; then
  _install_target "Antigravity CLI" "$_AGY_DIR" "${_AGY_DIR}/settings.json" "1"
fi

# ---------- 完成 ----------
echo ""
echo "$(_green '✓ 安装完成')"
echo ""
echo "$(_smoke '生效方式:')"
if [ "$_WANT_CLAUDE" -eq 1 ]; then
  echo "  · Claude Code: 新开会话即可生效，或当前会话执行 /statusline 重载"
fi
if [ "$_WANT_AGY" -eq 1 ]; then
  echo "  · Antigravity CLI: 新开 agy 会话即可生效，或当前会话执行 /statusline on 启用"
fi
if [ "$_WANT_CLAUDE" -eq 1 ]; then
  echo ""
  echo "$(_smoke 'GLM / Kimi token limit (Claude Code):')"
  echo "  · 首次渲染同步获取（约 0.5-1s），之后 60s 缓存 + 后台静默刷新"
  echo "  · 缓存文件: ${_CLAUDE_DIR}/.statusline-sage-quota.json"
  echo "  · 强制刷新: rm ${_CLAUDE_DIR}/.statusline-sage-quota.json"
fi
if [ "$_WANT_AGY" -eq 1 ]; then
  echo ""
  echo "$(_smoke 'Antigravity CLI:')"
  echo "  · 直接消费 stdin JSON（.quota / .plan_tier / .cycle_mode），零网络请求、不读 ~/.claude/settings.json"
  echo "  · 卸载: 删除 ${_AGY_DIR}/statusline-sage.sh，或执行 /statusline delete"
fi
echo ""
echo "$(_smoke '旧脚本保留:') 原 ~/.claude/statusline-avit.sh / statusline-command.sh 未被删除，可自行清理"
