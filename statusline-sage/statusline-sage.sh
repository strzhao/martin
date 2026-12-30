#!/usr/bin/env bash
# =============================================================================
# statusline-sage.sh — Sage 色彩体系 · Claude Code / Antigravity CLI 状态栏
# -----------------------------------------------------------------------------
# 功能模块：
#   1. 路径压缩  — 项目名 + worktree 优先（martin ⎇ feature-x），不再裸露长路径
#   2. git 状态  — 分支 / dirty 计数 / ahead-behind / worktree 自动识别
#   3. 订阅限额 — Claude Code：双 provider 显式识别（按 ANTHROPIC_BASE_URL 主机名白名单）：
#                  GLM（bigmodel.cn / z.ai）→ quota/limit，双窗口 5h + weekly +
#                  （TOKENS_LIMIT=coding-plan 订阅 / CREDIT_LIMIT=credit 资源包，同构同渲染）；
#                  高峰期倍率提示（14-18点 ×3，仅 glm-5.2/5-turbo）；
#                  Kimi（kimi.com / moonshot.cn|ai）→ /coding/v1/usages（Bearer 认证），
#                  新套餐 usages ratio pools：5h + 月度共享总池；旧套餐回退 limits[] 5h + 顶层 usage 周窗口；
#                  未命中的端点（如 deepseek）→ 限额区整段隐藏（不发请求/不留占位）。
#                  带 60s 缓存 + 后台刷新防阻塞
#                Antigravity CLI（.product == "antigravity"）：直接消费 stdin JSON 的
#                  .quota（零网络请求、不读 ~/.claude/settings.json），按当前模型族
#                  （gemini-* / 3p-*）筛选并按窗口名（5h / weekly）渲染已用百分比（AGY）
#   4. 上下文    — context window 使用百分比（多版本字段兼容）
#   5. 模型      — 当前模型名 + 套餐名身份簇（「套餐 · 模型」）：
#                  Claude Code 走 cc-switch token 指纹匹配；Antigravity 走 .plan_tier
#   6. 模式      — Claude Code .output_style.name / Antigravity .cycle_mode
#   7. 会话标识  — 行尾 sid <uuid>（两端均读 stdin .session_id；Antigravity 旧版
#                  只有 .conversation_id 时回落），供复制直接喂
#                  claude --resume <id> / agy --conversation <id>；缺失整段隐藏（fail-open）
# 色彩体系：https://stringzhao.life/colors（苔绿 Sage 为主色，truecolor 24-bit）
# 兼容：macOS bash 3.2（不使用 mapfile / 关联数组）
# =============================================================================

# ---------- 可调配置 ----------
CACHE_TTL_OK=60            # API 成功时缓存有效期（秒）
CACHE_TTL_FAIL=15          # API 失败时缓存有效期（秒，更短以便重试）
PLAN_TTL=60                # 套餐解析缓存有效期（秒；缓存键 = {token 指纹, ANTHROPIC_MODEL}）
REFRESH_DEBOUNCE=30        # 后台刷新防抖窗口（秒），避免每次渲染都 fork curl
GLM_API_TIMEOUT=3          # 后台刷新 curl 超时（秒）
GLM_FIRST_TIMEOUT=2        # 冷启动首次同步获取 curl 超时（秒，仅一次性阻塞）
GLM_HIGH=85                # 用量阈值：≥ 此值用朱红 vermillion
GLM_MID=60                 # 用量阈值：≥ 此值用琥 amber
PATH_TTY_SAFE=1            # 始终输出 ANSI（Claude Code 终端支持 truecolor）

# ---------- 高峰期倍率（GLM Coding Plan 计费规则，写死）----------
# quota API（/api/monitor/usage/quota/limit）只返回用量百分比，不返回倍率；
# 倍率属于计费策略，源自官方文档：docs.bigmodel.cn/cn/coding-plan/faq
#   GLM-5.2 / GLM-5-Turbo（高阶，对标 Opus）：高峰期 3 倍、非高峰期 2 倍
#   GLM-4.7（对标 Sonnet）：1 倍，无高峰加成（故非高阶模型不显示倍率）
# 限时福利（至 9 月底）：GLM-5.2/5-Turbo 非高峰期降为 1 倍（高峰期不变，仍 3 倍）
PEAK_START=14              # 高峰期起始小时（UTC+8，含）
PEAK_END=18                # 高峰期结束小时（UTC+8，不含，即 [14,18)）
PEAK_RATE=3                # 高峰期高阶模型消耗倍率
# 受高峰倍率影响的高阶模型 display_name 模式（ERE，大小写不敏感）
# 匹配 glm-5.2 / glm-5-turbo（历史模型自动切 glm-5.2）；glm-4.x 不含 5 系，自动排除
PEAK_MODELS='glm-5\.2|glm-5-turbo'

CACHE_FILE="${HOME}/.claude/.statusline-sage-quota.json"
REFRESH_FLAG="${HOME}/.claude/.statusline-sage-refreshing"
PLAN_CACHE_FILE="${HOME}/.claude/.statusline-sage-plan.json"  # 套餐解析缓存（纯本地解析，独立于 quota 网络缓存）

# ---------- Sage 色彩（truecolor 24-bit）----------
# hex → RGB 对照见仓库 COLORS / README
c_reset=$'\033[0m'
_sage()        { printf '\033[38;2;58;125;104m'; }   # #3A7D68 苔绿   品牌主色 / clean
_sage_light()  { printf '\033[38;2;82;166;136m'; }   # #52A688 苔浅   路径 / 活跃
_amber()       { printf '\033[38;2;212;146;10m'; }   # #D4920A 琥     warning / 中用量
_vermillion()  { printf '\033[38;2;217;79;61m'; }    # #D94F3D 朱     error / 高用量
_sky()         { printf '\033[38;2;59;135;204m'; }   # #3B87CC 天     模型 / info
_smoke()       { printf '\033[38;2;143;143;141m'; }  # #8F8F8D 烟     分隔符 / 辅助

# 按百分比选色：高→朱，中→琥，低→苔绿
# $1 = 百分比（允许小数 / 空）
_level_color() {
  local p="${1%.*}"
  case "$p" in
    ''|*[!0-9]*) _sage; return ;;
  esac
  if   [ "$p" -ge "$GLM_HIGH" ]; then _vermillion
  elif [ "$p" -ge "$GLM_MID"  ]; then _amber
  else                                _sage
  fi
}

# 高峰期倍率提示 —— GLM Coding Plan 计费规则（写死，见上方 PEAK_* 配置）
# 独立于 quota 用量：反映"当前时段的计费倍率"，而非"已用多少"——即便 quota 接口挂了，
# 高峰期 glm-5.2 仍按 3 倍消耗，故此提示独立于 _render_glm_cache 的成败。
# 仅当 本地时区(强制 UTC+8) 小时 ∈ [PEAK_START, PEAK_END) 且 当前模型为高阶模型 时输出
# 返回带朱红着色的 " ×N"（N=PEAK_RATE），否则输出空。$model 在调用点已赋值。
_glm_peak() {
  local h m_lc
  h="$(TZ='Asia/Shanghai' date +%H 2>/dev/null)"
  # 高峰判定：小时落在 [PEAK_START, PEAK_END)（如 14..17 ∈ [14,18)）；date 失败则保守不显示
  [ -n "$h" ] && [ "$h" -ge "$PEAK_START" ] 2>/dev/null && [ "$h" -lt "$PEAK_END" ] 2>/dev/null || return
  # 仅高阶模型受倍率影响（glm-4.x 为 1 倍，不显示）；大小写不敏感匹配 display_name
  m_lc="$(printf '%s' "$model" | tr '[:upper:]' '[:lower:]')"
  printf '%s' "$m_lc" | grep -qE "$PEAK_MODELS" 2>/dev/null || return
  printf ' %s×%s%s' "$(_vermillion)" "$PEAK_RATE" "$c_reset"
}

# ---------- 读取 stdin（一次 jq，兼容 bash 3.2 用 while+process substitution）----------
_raw_input="$(cat 2>/dev/null)"
[ -z "$_raw_input" ] && _raw_input='{}'

# 一次性提取所有字段，避免多次 jq 调用
_fields=()
while IFS= read -r _line; do _fields+=("$_line"); done < <(
  printf '%s' "$_raw_input" | jq -r '
    (.model.display_name // ""),
    (.workspace.current_dir // ""),
    (.workspace.project_dir // ""),
    (.output_style.name // "default"),
    ((.context_window.used_percentage // "") | tostring),
    ((.context_window.remaining_percentage // "") | tostring),
    (.product // ""),
    (.cwd // ""),
    (.plan_tier // ""),
    (.cycle_mode // ""),
    (.session_id // ""),
    (.conversation_id // "")
  ' 2>/dev/null
)
model="${_fields[0]:-}"
cur_dir="${_fields[1]:-}"
proj_dir="${_fields[2]:-}"
out_style="${_fields[3]:-default}"
ctx_used="${_fields[4]:-}"
ctx_remain="${_fields[5]:-}"
_product="${_fields[6]:-}"
_cwd="${_fields[7]:-}"
_plan_tier="${_fields[8]:-}"
_cycle_mode="${_fields[9]:-}"
_sid="${_fields[10]:-}"
[ -z "$_sid" ] && _sid="${_fields[11]:-}"   # Antigravity 旧版仅带 .conversation_id 时回落（新版两者同值）
[ -z "$cur_dir" ] && cur_dir="$_cwd"
[ -z "$cur_dir" ] && cur_dir="$PWD"

# ---------- git + worktree（合并 git 调用以降低延迟）----------
# 只读保障：跳过可选锁 —— git status 不刷新/不写 index，避免与并行 git 操作争抢 index.lock
export GIT_OPTIONAL_LOCKS=0
_git_part=""
_proj_name=""
# 一次 rev-parse 取多个值（is-inside-work-tree / git-dir / common-dir / toplevel / branch / short hash）
_git_parse=()
while IFS= read -r _l; do _git_parse+=("$_l"); done < <(
  git -C "$cur_dir" rev-parse --is-inside-work-tree --absolute-git-dir \
    --git-common-dir --show-toplevel --abbrev-ref HEAD --short HEAD 2>/dev/null
)
if [ "${_git_parse[0]:-}" = "true" ]; then
  _git_dir="${_git_parse[1]:-}"
  _common_rel="${_git_parse[2]:-}"
  _toplevel="${_git_parse[3]:-}"
  _abbrev="${_git_parse[4]:-}"
  _shorthash="${_git_parse[5]:-}"
  # 分支名：正常用 abbrev，detached（HEAD）用 short hash
  if [ "$_abbrev" = "HEAD" ] && [ -n "$_shorthash" ]; then
    _branch="$_shorthash"
  else
    _branch="${_abbrev:-detached}"
  fi

  # worktree 判定：absolute-git-dir 与 common-dir（解析为绝对）不同 → 处于 worktree
  _common_abs=""
  [ -n "$_common_rel" ] && _common_abs="$(cd "$cur_dir" && cd "$_common_rel" 2>/dev/null && pwd)"
  _main_root=""; [ -n "$_common_abs" ] && _main_root="$(dirname "$_common_abs")"
  # 项目名取主仓库根（worktree 场景也指向主仓库名，如 martin）
  [ -n "$_main_root" ] && _proj_name="$(basename "$_main_root")"

  _in_wt=0
  [ -n "$_git_dir" ] && [ -n "$_common_abs" ] && [ "$_git_dir" != "$_common_abs" ] && _in_wt=1

  # dirty 文件计数
  _dirty="$(git -C "$cur_dir" status --porcelain 2>/dev/null | grep -c . )"

  # ahead / behind upstream（无 upstream 时 rev-list 失败 → _ab 留空，省一次判定调用）
  _ab=""
  _counts="$(git -C "$cur_dir" rev-list --left-right --count '@{u}...HEAD' 2>/dev/null)" || _counts=""
  if [ -n "$_counts" ]; then
    _behind="$(printf '%s' "$_counts" | cut -f1)"
    _ahead="$(printf '%s' "$_counts" | cut -f2)"
    [ -n "$_ahead" ] && [ "$_ahead" -gt 0 ] 2>/dev/null && _ab="${_ab}↑${_ahead}"
    [ -n "$_behind" ] && [ "$_behind" -gt 0 ] 2>/dev/null && _ab="${_ab}↓${_behind}"
  fi

  # 组装 git 区
  if [ "$_in_wt" = "1" ]; then
    _wt_name="$(basename "$_toplevel")"
    _git_part="$(_amber)⎇${c_reset}$(_sage_light)${_branch}${c_reset} $(_smoke)⌥${_wt_name}${c_reset}"
  else
    _git_part="$(_sage)⎇${c_reset}$(_sage_light)${_branch}${c_reset}"
  fi
  [ -n "$_dirty" ] && [ "$_dirty" -gt 0 ] 2>/dev/null && _git_part="${_git_part} $(_vermillion)●${_dirty}${c_reset}"
  [ -n "$_ab" ] && _git_part="${_git_part} $(_smoke)${_ab}${c_reset}"
fi

# ---------- 路径区（项目名 + worktree 优先）----------
# 主仓库：显示项目名；worktree 的具体名已在 git 区用 ⌥ 标注
_path_part=""
if [ -n "$_proj_name" ]; then
  _path_part="$(_smoke)·${c_reset}$(_sage_light)${_proj_name}${c_reset}"
elif [ -n "$cur_dir" ]; then
  # 非 git 目录兜底：显示当前目录 basename
  _path_part="$(_smoke)·${c_reset}$(_sage_light)$(basename "$cur_dir")${c_reset}"
fi

# ---------- 订阅限额（GLM / Kimi 双 provider，缓存 + 后台刷新）----------
_now="$(date +%s)"

# 从 ~/.claude/settings.json 读取 base url / token（环境变量优先）
_read_glm_env() {
  local sf="${HOME}/.claude/settings.json"
  [ -z "$ANTHROPIC_BASE_URL" ]   && ANTHROPIC_BASE_URL="$(jq -r '.env.ANTHROPIC_BASE_URL // empty' "$sf" 2>/dev/null)"
  [ -z "$ANTHROPIC_AUTH_TOKEN" ] && ANTHROPIC_AUTH_TOKEN="$(jq -r '.env.ANTHROPIC_AUTH_TOKEN // empty' "$sf" 2>/dev/null)"
  [ -z "$ANTHROPIC_MODEL" ]      && ANTHROPIC_MODEL="$(jq -r '.env.ANTHROPIC_MODEL // empty' "$sf" 2>/dev/null)"
}

# 按 ANTHROPIC_BASE_URL 主机名显式识别订阅 provider：kimi / glm（白名单，不做 catch-all 回落）
# 未命中白名单（如 deepseek 等其它端点）或识别失败 → 输出空串，调用方据此隐藏限额区（fail-open）
# 白名单：Kimi = kimi.com / moonshot.cn / moonshot.ai；GLM = bigmodel.cn / z.ai（均含子域）
# 需在 _read_glm_env 之后调用
_detect_provider() {
  local base host
  base="$(printf '%s' "${ANTHROPIC_BASE_URL:-}" | tr '[:upper:]' '[:lower:]')"
  base="${base#*://}"   # 去协议前缀（无协议时原样保留）
  host="${base%%/*}"    # 取主机段（去 path）
  host="${host%%:*}"    # 去端口
  case "$host" in
    kimi.com|*.kimi.com|moonshot.cn|*.moonshot.cn|moonshot.ai|*.moonshot.ai)
      printf 'kimi' ;;
    bigmodel.cn|*.bigmodel.cn|z.ai|*.z.ai)
      printf 'glm' ;;
    *)
      printf '' ;;
  esac
}

# ---------- 套餐解析（cc-switch DB 只读消费）----------
# 解析当前生效 token 对应的 cc-switch 套餐条目名，紧贴 model 渲染身份簇「套餐 · 模型」。
# 数据源：~/.cc-switch/cc-switch.db providers 表（仅 app_type='claude'，sqlite3 -readonly 只读）。
# 匹配链：token sha256 前 8 位指纹命中集合 →
#   唯一命中取之；撞车（同一把 key 配多个条目名）时固定消歧：
#   ① 条目 settings_config 的 env.ANTHROPIC_MODEL 与当前 env 精确相等优先
#   ② is_current=1 优先  ③ sort_index 最小兜底（全同取查询序先到者，SQL 已 ORDER BY rowid）。
# fail-open：token 空 / DB 缺失 / schema 变更 / 损坏 / 无匹配 → 输出空（隐藏套餐段）；
#   DB 缺失时即使缓存仍新鲜也隐藏（fail-open 优先于缓存命中）。
# token 本体零输出零落盘（契约硬约束）：缓存只存 8 位指纹；
# 缓存键 = {fp, active_model} 二元组（撞车场景换 model 立即重扫），TTL PLAN_TTL。
_resolve_plan() {
  local tok="${ANTHROPIC_AUTH_TOKEN:-}"
  [ -z "$tok" ] && return 0
  local fp; fp="$(printf '%s' "$tok" | shasum -a 256 2>/dev/null | cut -c1-8)"
  [ -z "$fp" ] && return 0

  local db="${HOME}/.cc-switch/cc-switch.db"
  [ -f "$db" ] || return 0
  local am="${ANTHROPIC_MODEL:-}"

  # 缓存命中（fp + active_model 双键全等且 < TTL）→ 直接用，免扫 DB
  if [ -f "$PLAN_CACHE_FILE" ]; then
    local _hit _c_ts _c_plan
    _hit="$(jq -r --arg fp "$fp" --arg am "$am" \
      'select(.fp == $fp and .am == $am) | (.ts // 0), (.plan // "")' \
      "$PLAN_CACHE_FILE" 2>/dev/null)"
    if [ -n "$_hit" ]; then
      _c_ts="$(printf '%s\n' "$_hit" | sed -n '1p')"
      _c_plan="$(printf '%s\n' "$_hit" | sed -n '2p')"
      case "$_c_ts" in ''|*[!0-9]*) _c_ts="" ;; esac
      if [ -n "$_c_ts" ] && [ "$((_now - _c_ts))" -lt "$PLAN_TTL" ]; then
        printf '%s' "$_c_plan"
        return 0
      fi
    fi
  fi

  # 单次 SQL：token 与 model 经 json_extract 一并取出；
  # json_valid 守卫让单条目非法 JSON 不拖垮全表扫描（该条目按无 token 跳过）
  local rows
  rows="$(sqlite3 -readonly -separator $'\t' "$db" "SELECT name, is_current, sort_index, CASE WHEN json_valid(settings_config) THEN json_extract(settings_config,'\$.env.ANTHROPIC_AUTH_TOKEN') END, CASE WHEN json_valid(settings_config) THEN json_extract(settings_config,'\$.env.ANTHROPIC_MODEL') END FROM providers WHERE app_type='claude' ORDER BY rowid;" 2>/dev/null)" || rows=""

  # 匹配链消歧：mm（model 精确相等）> mc（is_current）> si（sort_index 最小）> 先到者
  local _name _cur _si _rtok _rmodel _rfp
  local best_name="" best_mm=0 best_mc=0 best_si=""
  while IFS=$'\t' read -r _name _cur _si _rtok _rmodel; do
    [ -n "$_rtok" ] || continue
    _rfp="$(printf '%s' "$_rtok" | shasum -a 256 2>/dev/null | cut -c1-8)"
    [ "$_rfp" = "$fp" ] || continue
    local mm=0 mc=0
    { [ -n "$am" ] && [ "$_rmodel" = "$am" ]; } && mm=1
    [ "${_cur:-}" = "1" ] && mc=1
    case "$_si" in ''|*[!0-9]*) _si="" ;; esac
    local take=0
    if [ -z "$best_name" ]; then take=1
    elif [ "$mm" -gt "$best_mm" ]; then take=1
    elif [ "$mm" -eq "$best_mm" ]; then
      if [ "$mc" -gt "$best_mc" ]; then take=1
      elif [ "$mc" -eq "$best_mc" ] && [ -n "$_si" ]; then
        { [ -z "$best_si" ] || [ "$_si" -lt "$best_si" ]; } && take=1
      fi
    fi
    if [ "$take" = "1" ]; then
      best_name="$_name"; best_mm=$mm; best_mc=$mc; best_si="$_si"
    fi
  done <<< "$rows"

  # 原子写缓存（空结果也缓存：TTL 内未命中场景免重扫）
  local _tmp="${PLAN_CACHE_FILE}.tmp"
  jq -cn --arg fp "$fp" --arg am "$am" --arg plan "$best_name" --arg ts "$_now" \
    '{fp:$fp, am:$am, plan:$plan, ts:($ts|tonumber)}' \
    > "$_tmp" 2>/dev/null && mv -f "$_tmp" "$PLAN_CACHE_FILE" 2>/dev/null

  printf '%s' "$best_name"
  return 0
}

# 同步抓取 quota 并原子写入缓存
_fetch_quota_sync() {
  local _timeout="${1:-$GLM_API_TIMEOUT}"
  _read_glm_env
  local domain base="${ANTHROPIC_BASE_URL:-}"
  domain="$(printf '%s' "$base" | sed -E 's#(https?://[^/]+).*#\1#')"
  [ -z "$domain" ] || [ -z "$ANTHROPIC_AUTH_TOKEN" ] && return 1

  local provider; provider="$(_detect_provider)"
  # 未识别 provider（非 Kimi / GLM 系端点）→ 不发任何请求直接返回（防后台刷新空转）
  [ -z "$provider" ] && return 1
  local resp ts; ts="$(date +%s)"

  if [ "$provider" = "kimi" ]; then
    # Kimi for Coding：GET /coding/v1/usages（必须 Bearer 前缀，裸 token 401）
    # 新套餐：usages.limit_5h / limit_month_total 的 used_ratio（月度共享总池）；
    # 旧套餐：limits[] 中 window.duration=300 + timeUnit=MINUTE → 5h，顶层 usage → 周；
    # 数值为字符串；used 缺失时用 limit - remaining 兜底（对齐官方 _to_usage_row）。
    resp="$(curl -s --max-time "$_timeout" \
      "${domain}/coding/v1/usages" \
      -H "Authorization: Bearer ${ANTHROPIC_AUTH_TOKEN}" \
      -H 'Accept: application/json' 2>/dev/null)" || return 1
    [ -z "$resp" ] && return 1

    # 用 jq 直接构造与 GLM 同构的缓存 JSON（resetTime 为 ISO8601 UTC 字符串，字典序即时间序）。
    # 新套餐优先读 usages.used_ratio：limit_5h + limit_month_total（月度共享总池）；
    # 旧套餐回退 limits[] + 顶层 usage（周）。limit_month_code 只是总池拆分，不是独立窗口。
    printf '%s' "$resp" | jq -c --arg ts "$ts" '
      def _num: try tonumber catch null;
      def pct($d):
        if $d == null then null
        else
          ( ($d.used|_num) // ( ($d.limit|_num) as $l0 | ($d.remaining|_num) as $r0
                                | if $l0 != null and $r0 != null then $l0 - $r0 else null end ) ) as $u
          | ($d.limit|_num) as $l
          | if $u != null and $l != null and $l > 0 then (($u * 100 / $l) | floor) else null end
        end;
      def ratio_pct($d):
        if ($d|type) != "object" or $d.used_ratio == null then null
        else ($d.used_ratio|_num) as $r
          | if $r != null and $r >= 0 then (($r * 100 + 0.5) | floor) else null end
        end;
      { ts:   ($ts|tonumber),
        ok:   1,
        provider: "kimi",
        level: (.user.membership.level // null),
        tokens: ( [
                    ( if ratio_pct(.usages.limit_5h) != null
                      then { p: ratio_pct(.usages.limit_5h), r: .usages.limit_5h.reset_time, k: "5h" }
                      else (.limits[]? | select(.window.duration == 300 and ((.window.timeUnit // "") | test("MINUTE")))
                            | { p: pct(.detail), r: .detail.resetTime, k: "5h" })
                      end ),
                    ( if ratio_pct(.usages.limit_month_total) != null
                      then { p: ratio_pct(.usages.limit_month_total), r: .usages.limit_month_total.reset_time, k: "mo" }
                      else { p: pct(.usage), r: .usage.resetTime, k: "wk" }
                      end )
                  ]
                  | map(select(.p != null)) | sort_by(.r) ) }
    ' > "${CACHE_FILE}.tmp" 2>/dev/null && mv -f "${CACHE_FILE}.tmp" "$CACHE_FILE" 2>/dev/null
    return
  fi

  # GLM：GET /api/monitor/usage/quota/limit（裸 token 认证）
  # limits[].type 按账号计费类型二选一：TOKENS_LIMIT（coding-plan 订阅）/ CREDIT_LIMIT（credit 资源包），
  # 字段同构（unit=3+number=5 → 5h 窗口、unit=6+number=1 → 周窗口，percentage=已用%，nextResetTime=ms epoch），
  # 故两类都收，渲染不区分。
  resp="$(curl -s --max-time "$_timeout" \
    "${domain}/api/monitor/usage/quota/limit" \
    -H "Authorization: ${ANTHROPIC_AUTH_TOKEN}" \
    -H 'Accept-Language: en-US,en' 2>/dev/null)" || return 1
  [ -z "$resp" ] && return 1

  # 用 jq 直接构造缓存 JSON（避免 shell 拼接引号 / 转义出错）
  # sort_by(.r)：reset 时间升序 → 第一个为短周期窗口(5h)，最后一个为长周期窗口(weekly)
  printf '%s' "$resp" | jq -c --arg ts "$ts" '
    { ts:   ($ts|tonumber),
      ok:   1,
      provider: "glm",
      level: (.data.level // null),
      tokens: ( [ (.data.limits[]? | select(.type=="TOKENS_LIMIT" or .type=="CREDIT_LIMIT")
                   | { p: (.percentage|floor), r: .nextResetTime }) ]
                | sort_by(.r) ) }
  ' > "${CACHE_FILE}.tmp" 2>/dev/null && mv -f "${CACHE_FILE}.tmp" "$CACHE_FILE" 2>/dev/null
}

# 后台刷新（带防抖，避免每次渲染都 fork）
_refresh_bg() {
  if [ -f "$REFRESH_FLAG" ]; then
    local ft; ft="$(cat "$REFRESH_FLAG" 2>/dev/null)"
    if [ -n "$ft" ] && [ "$((_now - ft))" -lt "$REFRESH_DEBOUNCE" ]; then
      return 0
    fi
  fi
  printf '%s' "$_now" > "$REFRESH_FLAG" 2>/dev/null
  # 子 shell 后台抓取，完成后清标记；与 statusline 渲染解耦，绝不阻塞
  ( _fetch_quota_sync >/dev/null 2>&1; rm -f "$REFRESH_FLAG" 2>/dev/null ) &
  disown 2>/dev/null || true
}

# 从缓存文件渲染限额区到 _glm_part（无可显示数据时返回非 0）
_render_glm_cache() {
  # 单次 jq 提取 level / token 数 / 短窗口百分比 / 长窗口百分比与标签 / provider
  # 逐行输出（勿用 @tsv + IFS=tab read：tab 属 IFS 空白，连续空字段会被塌缩，
  # 中段字段一空就整体左移错位——曾把 provider "glm" 错位进百分比槽渲染出 "GLM glm%"）
  local _parsed _level _n _short_p _long_p _long_k _prov
  _parsed="$(jq -r '
    (.level // ""),
    ((.tokens // []) | length),
    ((.tokens // [{}])[0].p // ""),
    ((.tokens // [{}])[-1].p // ""),
    ((.tokens // [{}])[-1].k // "wk"),
    (.provider // "glm")
  ' "$CACHE_FILE" 2>/dev/null)" && [ -n "$_parsed" ] || return 1
  { read -r _level; read -r _n; read -r _short_p; read -r _long_p; read -r _long_k; read -r _prov; } <<< "$_parsed"
  # 防御：百分比必须为纯数字（空 / 含非数字 → 视为无数据，回落占位符）
  case "$_short_p" in ''|*[!0-9]*) return 1 ;; esac
  case "$_long_k" in wk|mo) ;; *) _long_k="wk" ;; esac
  local _label="GLM"; [ "$_prov" = "kimi" ] && _label="KIMI"
  if [ "${_n:-0}" -ge 2 ] 2>/dev/null; then
    case "$_long_p" in ''|*[!0-9]*) return 1 ;; esac
    _glm_part="$(_smoke)${_label}${c_reset} $(_level_color "$_short_p")5h:${_short_p}%${c_reset} $(_level_color "$_long_p")${_long_k}:${_long_p}%${c_reset}"
  else
    _glm_part="$(_smoke)${_label}${c_reset} $(_level_color "$_short_p")${_short_p}%${c_reset}"
  fi
  return 0
}

# 从 Antigravity stdin JSON 的 .quota 渲染限额区到 _glm_part（零网络调用，fail-open）
# remaining_fraction (0..1) → 已用百分比 = floor((1 - remaining_fraction)*100 + 0.5)
# 先按当前模型族筛选桶（Claude/GPT → 3p-*；Gemini/Orchestrator → gemini-*），
# 再按桶名（*5h* / *week*|*wk*）归类 5h 与 wk（避免 5h 未使用缺 reset_in_seconds 排到最后或跨模型族串桶）
_render_agy_quota() {
  local _parsed _h5_p _wk_p _other_p
  _parsed="$(printf '%s' "$_raw_input" | jq -r '
    (((.model.id // "") + " " + (.model.display_name // "")) | ascii_downcase) as $m
    | (if ($m | test("claude|sonnet|opus|haiku|gpt|openai|\\bo[134]\\b")) then "3p"
       elif ($m | test("gemini|neon|carbon|helium|hydrogen|orchestrator")) then "gemini"
       else "" end) as $fam
    | ((.quota // {}) | if type == "object" then to_entries else [] end)
    | map(select((.value | type) == "object"
                 and (.value.disabled // false) != true
                 and (.value.remaining_fraction | type) == "number"))
    | map({
        k: (.key | ascii_downcase),
        p: ((((1 - .value.remaining_fraction) * 100) + 0.5) | floor | if . < 0 then 0 elif . > 100 then 100 else . end),
        r: (if (.value.reset_in_seconds | type) == "number" then .value.reset_in_seconds else null end)
      })
    | (if $fam != "" then
         (map(select(.k | startswith($fam + "-"))) as $matched
          | if ($matched | length) > 0 then $matched else . end)
       else
         (map(select(.k | startswith("gemini-"))) as $g
          | if ($g | length) > 0 then $g else . end)
       end)
    | map(. + {
        w: (if (.k | test("5h|5-hour|five.?hour")) then "5h"
            elif (.k | test("week|wk")) then "wk"
            elif (.r != null and .r > 86400) then "wk"
            elif (.r != null and .r > 0 and .r <= 21600) then "5h"
            else "" end)
      })
    | {
        h5: ([.[] | select(.w == "5h")][0].p // null),
        wk: ([.[] | select(.w == "wk")][0].p // null),
        other: ([.[] | select(.w == "")][0].p // null)
      }
    | ((.h5 // "") | tostring),
      ((.wk // "") | tostring),
      ((.other // "") | tostring)
  ' 2>/dev/null)" && [ -n "$_parsed" ] || return 1
  { read -r _h5_p; read -r _wk_p; read -r _other_p; } <<< "$_parsed"

  case "$_h5_p"    in ''|*[!0-9]*) _h5_p="" ;; esac
  case "$_wk_p"    in ''|*[!0-9]*) _wk_p="" ;; esac
  case "$_other_p" in ''|*[!0-9]*) _other_p="" ;; esac

  if [ -n "$_h5_p" ] && [ -n "$_wk_p" ]; then
    _glm_part="$(_smoke)AGY${c_reset} $(_level_color "$_h5_p")5h:${_h5_p}%${c_reset} $(_level_color "$_wk_p")wk:${_wk_p}%${c_reset}"
  elif [ -n "$_h5_p" ]; then
    _glm_part="$(_smoke)AGY${c_reset} $(_level_color "$_h5_p")5h:${_h5_p}%${c_reset}"
  elif [ -n "$_wk_p" ]; then
    _glm_part="$(_smoke)AGY${c_reset} $(_level_color "$_wk_p")wk:${_wk_p}%${c_reset}"
  elif [ -n "$_other_p" ]; then
    _glm_part="$(_smoke)AGY${c_reset} $(_level_color "$_other_p")${_other_p}%${c_reset}"
  else
    return 1
  fi
  return 0
}

# 渲染限额区
# Antigravity CLI（.product == "antigravity"）：直接读取 stdin .quota，不读 ~/.claude/settings.json，不发网络请求。
# Claude Code：按 ANTHROPIC_BASE_URL 白名单识别 Kimi / GLM（未命中端点整段隐藏，fail-open）。
_glm_part=""
if [ "$_product" = "antigravity" ]; then
  _render_agy_quota || _glm_part=""
else
  _read_glm_env
  _provider="$(_detect_provider)"
  if [ -n "$_provider" ]; then
    _provider_label="GLM"; [ "$_provider" = "kimi" ] && _provider_label="KIMI"
    if [ -f "$CACHE_FILE" ]; then
      _c_ts="$(jq -r '.ts // 0' "$CACHE_FILE" 2>/dev/null)"
      _c_ok="$(jq -r '.ok // 0' "$CACHE_FILE" 2>/dev/null)"
      _c_provider="$(jq -r '.provider // "glm"' "$CACHE_FILE" 2>/dev/null)"
      if [ "$_c_provider" != "$_provider" ]; then
        # 缓存是另一个 provider 的数据：同步重取（一次性）；
        # 仅当缓存已换成本 provider 才渲染，否则显示 … + 后台刷新（不展示错配数据）
        _fetch_quota_sync "$GLM_FIRST_TIMEOUT"
        [ "$(jq -r '.provider // "glm"' "$CACHE_FILE" 2>/dev/null)" = "$_provider" ] && _render_glm_cache
        [ -z "$_glm_part" ] && { _glm_part="$(_smoke)${_provider_label} …${c_reset}"; _refresh_bg; }
      else
        _ttl="$CACHE_TTL_OK"; [ "$_c_ok" = "0" ] && _ttl="$CACHE_TTL_FAIL"
        _age="$(($_now - ${_c_ts:-0}))"
        # 过期：仍输出旧缓存，同时后台刷新（不阻塞）
        [ "$_age" -ge "$_ttl" ] && _refresh_bg
        _render_glm_cache || { _glm_part="$(_smoke)${_provider_label} …${c_reset}"; _refresh_bg; }
      fi
    else
      # 冷启动：无缓存，同步获取一次（一次性阻塞 ≤ GLM_FIRST_TIMEOUT），之后靠缓存 / 后台刷新
      _fetch_quota_sync "$GLM_FIRST_TIMEOUT"
      _render_glm_cache || { _glm_part="$(_smoke)${_provider_label} …${c_reset}"; _refresh_bg; }
    fi

    # 高峰期倍率提示追加到 GLM 区尾部（独立于 quota 数据成败；未识别 provider 时随整段隐藏）
    _glm_part="${_glm_part}$(_glm_peak)"
  fi
fi

# ---------- context window ----------
_ctx_part=""
_ctx_val=""
if [ -n "$ctx_used" ] && [ "$ctx_used" != "null" ]; then
  _ctx_val="${ctx_used%.*}"
elif [ -n "$ctx_remain" ] && [ "$ctx_remain" != "null" ]; then
  _ctx_val="$((100 - ${ctx_remain%.*}))"
fi
if [ -n "$_ctx_val" ]; then
  _ctx_part="$(_level_color "$_ctx_val")ctx ${_ctx_val}%${c_reset}"
fi

# ---------- 模型 + 套餐（身份簇）----------
_model_part=""
if [ -n "$model" ] && [ "$model" != "null" ]; then
  _model_part="$(_sky)${model}${c_reset}"
  # 套餐名紧贴 model 组成身份簇：[苔浅 plan] [烟 ·] [天 model]；
  # Antigravity 直接消费 stdin .plan_tier（不读 cc-switch.db）；
  # Claude Code 走 _resolve_plan()；未命中 / 解析失败 → 仅 model；
  # stdin 缺 model 字段 → 整簇不渲染（防悬挂半簇）
  if [ "$_product" = "antigravity" ]; then
    _plan_name="$_plan_tier"
  else
    _plan_name="$(_resolve_plan)"
  fi
  if [ -n "$_plan_name" ]; then
    _model_part="$(_sage_light)${_plan_name}${c_reset} $(_smoke)·${c_reset} ${_model_part}"
  fi
fi

# ---------- 组装单行输出 ----------
_sep="$(_smoke)│${c_reset}"
_parts=()
[ -n "$_git_part" ]   && _parts+=("$_git_part")
[ -n "$_path_part" ]  && _parts+=("$_path_part")
[ -n "$_glm_part" ]   && _parts+=("$_glm_part")
[ -n "$_model_part" ] && _parts+=("$_model_part")
[ -n "$_ctx_part" ]   && _parts+=("$_ctx_part")
if [ "$_product" = "antigravity" ]; then
  if [ -n "$_cycle_mode" ] && [ "$_cycle_mode" != "default" ] && [ "$_cycle_mode" != "null" ]; then
    _parts+=("$(_amber)${_cycle_mode}${c_reset}")
  fi
elif [ -n "$out_style" ] && [ "$out_style" != "default" ] && [ "$out_style" != "null" ]; then
  _parts+=("$(_amber)${out_style}${c_reset}")
fi

# ---------- 会话标识（行尾，供复制）----------
# Claude Code .session_id / Antigravity .session_id（旧版回落 .conversation_id）；
# 标签烟 Smoke + 值苔浅 Sage Light；缺失整段隐藏（fail-open）
_sid_part=""
if [ -n "$_sid" ]; then
  _sid_part="$(_smoke)sid${c_reset} $(_sage_light)${_sid}${c_reset}"
  _parts+=("$_sid_part")
fi

_out=""
_i=0
for _p in "${_parts[@]}"; do
  if [ "$_i" -eq 0 ]; then _out="$_p"; else _out="${_out} ${_sep} ${_p}"; fi
  _i=$((_i + 1))
done

printf '%s' "$_out"
