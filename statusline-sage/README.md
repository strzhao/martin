# statusline-sage

> Sage 色彩体系的 Claude Code / Antigravity CLI 状态栏 —— 路径压缩 · git/worktree · 订阅限额（Claude Code：GLM / Kimi 自动识别；Antigravity：原生 `.quota` 零网络渲染）· 套餐识别 · 上下文用量 · 会话标识。

一个用 [stringzhao.life/colors](https://stringzhao.life/colors) 色彩体系重写的 Claude Code & Antigravity CLI `statusLine` 脚本。bash 主实现兼容 macOS 自带 bash 3.2，另附 Claude Code node 镜像 `statusline.mjs`；运行时仅需系统自带的 `jq` / `git` / `curl`（node 镜像需 `node`），自带订阅限额的本地缓存与后台刷新，**绝不阻塞输入**。

---

## 效果预览

单行布局，从左到右：`git 区 │ 路径区 │ 订阅限额 │ 模型 │ 上下文 │ 输出风格 │ 会话标识`

```
主仓库（clean）：  ⎇ main      │ · martin │ GLM 5h:6% wk:80% max │ glm-5.2[1m] │ ctx 12%
主仓库（dirty）：  ⎇ main ●3 ↑1 │ · martin │ GLM 5h:6% wk:80% max │ glm-5.2[1m] │ ctx 42%
worktree：        ⎇ feat-x ⌥wt-name │ · martin │ GLM 5h:6% wk:80% max │ ctx 45%
非 git 目录：     · tmp │ GLM 5h:6% wk:80% max │ glm-5.2[1m] │ ctx 5%
高峰期（14-18点）：⎇ main │ · martin │ GLM 5h:6% wk:80% max ×3 │ glm-5.2[1m] │ ctx 12%
Kimi 新套餐：     ⎇ main      │ · martin │ KIMI 5h:14% mo:67% │ k3.1-pro[1M] │ ctx 12%
Kimi 旧套餐：     ⎇ main      │ · martin │ KIMI 5h:18% wk:15% │ k3[1M] │ ctx 12%
套餐识别（cc-switch）：⎇ main │ · martin │ GLM 5h:6% wk:80% │ glm flash echo · glm-5.3[1M] │ ctx 12%
Antigravity CLI： ⎇ main      │ · martin │ AGY wk:6% │ Pro · Gemini 4 Neon (Medium) │ ctx 14% │ plan
会话标识（行尾）：⎇ main      │ · martin │ GLM 5h:6% wk:80% max │ glm-5.2[1m] │ ctx 12% │ sid 7049c779-5bd6-4554-b59e-8cec3c56c053
```

**色彩语义**（随用量/状态自动切换）：

- 分支名 / 项目名 → 苔浅 `Sage Light`
- `⎇` 标记：主仓库用苔绿 `Sage`，worktree 用琥 `Amber`
- 套餐名 → 苔浅 `Sage Light`，身份簇分隔 `·` → 烟 `Smoke`（`套餐 · 模型`，模型名天 `Sky`）
- dirty 计数 `●N` → 朱 `Vermillion`
- GLM / context 用量：< 60% 苔绿 `Sage`，60–85% 琥 `Amber`，≥ 85% 朱 `Vermillion`（Kimi 同理）
- 模型名 → 天 `Sky`，分隔符 `│` → 烟 `Smoke`，限额标签（`GLM`/`KIMI`）→ 烟 `Smoke`
- 高峰期倍率 `×3` → 朱 `Vermillion`（仅 14–18 点 UTC+8 且当前模型为 glm-5.2 / glm-5-turbo；glm-4.x 为 1 倍不显示）
- 会话标识 `sid <uuid>` → 标签烟 `Smoke`、值苔浅 `Sage Light`（行尾整段连续，终端双击即选中全串复制）

---

## 特性

| 模块 | 能力 |
|------|------|
| **路径压缩** | 项目名 + worktree 优先。主仓库只显示项目名（`martin`），worktree 额外用 `⌥wt-name` 标注；不再裸露 `/Users/.../long/path` |
| **git 状态** | 分支 / detached short-hash / dirty 计数 `●N` / ahead-behind `↑N↓N` / **worktree 自动识别**（基于 `--absolute-git-dir` vs `--git-common-dir`） |
| **订阅限额** | **双 provider 按 `ANTHROPIC_BASE_URL` 主机名显式识别**（`kimi.com`/`moonshot.cn|ai` → Kimi，`bigmodel.cn`/`z.ai` → GLM，**其它端点整段隐藏**）：双窗口 token limit（短周期 `5h` + 长周期 `wk`/`mo`）+ 套餐等级（GLM `max`/`pro`、Kimi `LEVEL_*`），60s 缓存 + 后台静默刷新；缓存带 provider 标记，切 provider 自动重取 |
| **上下文** | context window 使用百分比，兼容 `used_percentage` / `remaining_percentage` 多版本字段 |
| **套餐识别** | 读 `~/.cc-switch/cc-switch.db`（**只读**），以当前生效 token 的 sha256 前 8 位指纹匹配 cc-switch 条目名，紧贴模型名渲染「套餐 · 模型」身份簇；同 key 撞车按 `ANTHROPIC_MODEL` 相等 → `is_current` → `sort_index` 消歧；未命中/异常一律隐藏（fail-open）。60s 缓存，切套餐下一次渲染立即生效 |
| **模型** | 当前模型 `display_name` |
| **会话标识** | 行尾 `sid <uuid>`，两端均读 stdin `.session_id`（Antigravity 旧版缺省回落 `.conversation_id`），供复制直接喂 `claude --resume <id>` / `agy --conversation <id>`；缺失整段隐藏（fail-open），node 镜像版窄终端下最先被裁剪 |
| **性能** | 缓存命中 ~0.35s，冷启动一次性同步获取 ~0.85s；git 调用合并到 3 次 |

---

## 快速安装

```bash
git clone <本仓库>   # 或直接进入 statusline-sage/ 目录
cd statusline-sage
bash install.sh                # 自动检测本机已安装的 CLI（Claude Code / Antigravity）
bash install.sh --antigravity  # 仅安装到 Antigravity CLI（别名 --agy）
bash install.sh --claude       # 仅安装到 Claude Code
bash install.sh --all          # 同时安装到 Claude Code 与 Antigravity CLI
```

`install.sh` 会：

1. 检查依赖（`bash` / `jq` / `git` / `curl`）
2. 复制 `statusline-sage.sh` → `~/.claude/statusline-sage.sh` 和/或 `~/.gemini/antigravity-cli/statusline-sage.sh`
3. 在对应 `settings.json` 写入 `statusLine` 配置（**自动备份**原文件为 `settings.json.bak.<时间戳>`）

新开会话即生效（Claude Code 可执行 `/statusline` 重载；Antigravity CLI 可执行 `/statusline on` 启用）。

> **Antigravity CLI 原生适配**：当 stdin JSON 包含 `"product": "antigravity"` 时，脚本自动切换为 Antigravity 模式——直接读取 stdin 的 `.quota`（渲染 `AGY` 已用百分比，零网络请求）、`.plan_tier`（组成 `套餐 · 模型` 身份簇）、`.cycle_mode`（如 `plan` / `accept-edits` / `auto`）、`.session_id`（行尾会话标识，旧版仅 `.conversation_id` 时回落）与 `.cwd` 兜底，完全不读取 `~/.claude/settings.json` 或 `~/.cc-switch/cc-switch.db`。

> macOS 缺依赖时：`brew install jq`（`git`/`curl`/`bash` 系统自带）。

### 手动安装

```bash
cp statusline-sage.sh ~/.claude/statusline-sage.sh
chmod +x ~/.claude/statusline-sage.sh
# 然后在 ~/.claude/settings.json 加入：
#   "statusLine": { "type": "command", "command": "bash ~/.claude/statusline-sage.sh", "padding": 0 }
```

Claude Code 若使用 node 镜像，则同步仓内真源并保持 `settings.json` 的 `statusLine.command` 指向它：

```bash
cp statusline.mjs ~/.claude/statusline.mjs
#   "statusLine": { "type": "command", "command": "node ~/.claude/statusline.mjs" }
```

> `~` 在 `settings.json` 的 `command` 里不会被 shell 展开，需写绝对路径，例如 `bash /Users/<you>/.claude/statusline-sage.sh`。`install.sh` 已自动处理 bash 版。

---

## 配色体系（[stringzhao.life/colors](https://stringzhao.life/colors)）

> 完整设计资产（品牌色、核心/辅助色板、色彩关系、CSS Tokens、交互原则、本脚本的取色映射）见 [`COLORS.md`](COLORS.md)。

以「苔绿 Sage」为品牌主色，暖黑/暖白构成基底，遵循**克制原则**：品牌色仅作小面积点睛，不大面积铺陈。脚本使用 truecolor（24-bit）ANSI，需现代终端支持。

### 核心色板

| 名称 | HEX | RGB | 严格用途 |
|------|-----|-----|----------|
| 苔绿 Sage | `#3A7D68` | 58,125,104 | 品牌主色、clean git `⎇`、低用量指标 |
| 苔浅 Sage Light | `#52A688` | 82,166,136 | 路径 / 分支名（活跃态） |
| 琥 Amber | `#D4920A` | 212,146,10 | warning、中用量、worktree `⎇` 标记 |
| 朱 Vermillion | `#D94F3D` | 217,79,61 | error、高用量、dirty `●N` |
| 天 Sky | `#3B87CC` | 59,135,204 | 模型名 / info |

### 基底与灰阶

| 名称 | HEX | RGB | 用途 |
|------|-----|-----|------|
| 暖黑 Ink | `#1A1A18` | 26,26,24 | 暗终端标题基底（备用） |
| 暖白 Warm White | `#F7F6F1` | 247,246,241 | 亮终端基底（备用） |
| 炭 Charcoal | `#595957` | 89,89,87 | 副文本（备用） |
| 烟 Smoke | `#8F8F8D` | 143,143,141 | 分隔符 `│` / 辅助标签 |
| 苔淡 Sage Mist | `#E8F2EE` | 232,242,238 | tag 背景（备用，浅色场景） |

> 想换配色：编辑 `statusline-sage.sh` 顶部的 `_sage()` / `_amber()` / `_vermillion()` 等函数里的 RGB 三元组即可。

---

## 订阅限额原理（GLM / Kimi）

脚本按 `ANTHROPIC_BASE_URL` 的主机名**显式识别** provider（`kimi.com` / `moonshot.cn|ai` → Kimi，`bigmodel.cn` / `z.ai` → GLM）；**未命中白名单的端点（如 deepseek）→ 限额区整段隐藏**——判定先于一切网络请求（不发注定失败的请求）、不留占位符与分隔符，识别异常同样退化为隐藏（fail-open）。两个 provider 的数据统一收敛为同构缓存 `{ ts, ok, provider, level, tokens: [{p, r, k}] }`（`p`=用量百分比，`r`=reset 时间，`k`=窗口标签 `5h`/`wk`/`mo`，旧缓存缺省按 `wk`），渲染层不感知接口差异。

### GLM Coding Plan

参考开源项目 [jeongsk/glm-coding-plan-statusline](https://github.com/jeongsk/glm-coding-plan-statusline) 的接口与数据结构，用纯 bash + curl 自实现（无 node 依赖）。

**接口**

```
GET {domain}/api/monitor/usage/quota/limit
Header: Authorization: <ANTHROPIC_AUTH_TOKEN>          # 裸 token
        Accept-Language: en-US,en
```

- `domain` 从 `ANTHROPIC_BASE_URL` 提取协议+主机，例如 `https://open.bigmodel.cn`（也支持 `api.z.ai` / `dev.bigmodel.cn`）
- `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN` 优先读环境变量，回退读 `~/.claude/settings.json` 的 `env` 字段

**返回数据**（节选）

```jsonc
{ "code": 200, "data": {
    "level": "max",                  // 套餐等级
    "limits": [
      { "type": "TOKENS_LIMIT", "percentage": 6,  "nextResetTime": 1781880989425 }, // 短周期(5h)
      { "type": "TOKENS_LIMIT", "percentage": 80, "nextResetTime": 1782097284978 }, // 长周期(weekly)
      { "type": "TIME_LIMIT",   "percentage": 1,  ... }                              // MCP 工具次数
    ]
  }
}
```

**limits[].type 按账号计费类型二选一**（2026-09-15 实证）：`TOKENS_LIMIT`（coding-plan 订阅账号）/ `CREDIT_LIMIT`（credit 资源包账号），字段同构（`percentage` = 已用%、`nextResetTime` = ms epoch；CREDIT 另带 `usage/currentValue/remaining`），脚本两类都收、渲染不区分。若 token 换成了另一计费类型的账号而限额区突然异常，先看返回里 `type` 是不是变了。

**窗口判定（启发式）**：把所有 `TOKENS_LIMIT` / `CREDIT_LIMIT` 按 `nextResetTime` 升序排列 —— reset 最近的为短周期窗口（标 `5h`），reset 最远的为长周期窗口（标 `wk`）。这样不依赖 `unit` 字段的语义猜测，自适应官方调整。

**高峰期倍率（写死）**：`quota/limit` 接口**只返回用量百分比，不返回倍率**——倍率属于计费策略。按[官方 FAQ](https://docs.bigmodel.cn/cn/coding-plan/faq)：GLM-5.2 / GLM-5-Turbo（对标 Opus 的高阶模型）在高峰期（每日 **14:00–18:00 UTC+8**）按 **3 倍**消耗额度（非高峰 2 倍；限时福利至 9 月底非高峰降为 1 倍）；GLM-4.x（对标 Sonnet）为 1 倍、无加成。脚本据此：当前小时 ∈ [14,18) 且模型匹配 `PEAK_MODELS` 时，在限额区尾部追加朱红 `×3`。该提示**独立于 quota 数据**——即便接口失败，高峰期 glm-5.2 仍按 3 倍消耗，提示照常显示。Kimi 无高峰倍率概念，`PEAK_MODELS` 正则天然不匹配 kimi 模型名。

### Kimi for Coding

实现对齐 Moonshot 官方 [kimi-cli](https://github.com/MoonshotAI/kimi-cli) 的 `/usage` 命令（`src/kimi_cli/ui/shell/usage.py`）。

**接口**

```
GET {domain}/coding/v1/usages
Header: Authorization: Bearer <ANTHROPIC_AUTH_TOKEN>    # 必须 Bearer 前缀，裸 token 401
        Accept: application/json
```

**返回数据**（新套餐实测节选，2026-12）

```jsonc
{
  "usage": { "limit": "100", "remaining": "100",
             "resetTime": "2026-12-31T19:09:16Z" },          // 旧周字段；新套餐可能是空壳
  "limits": [
    { "window": { "duration": 300, "timeUnit": "TIME_UNIT_MINUTE" },
      "detail": { "limit": "100", "used": "14", "remaining": "86",
                  "resetTime": "2026-12-28T16:09:16Z" } }
  ],
  "usages": {
    "limit_5h": { "used_ratio": 0.1444, "reset_time": "2026-12-28T16:09:15Z" },
    "limit_month_total": { "used_ratio": 0.6686, "reset_time": "2027-01-13T19:09:26Z" },
    "limit_month_code": { "used_ratio": 0.6681, "reset_time": "2027-01-13T19:09:26Z" }
  }
}
```

**解析优先级**（bash / node 一致）：

- **5h**：优先 `usages.limit_5h.used_ratio × 100`；缺失或非法时回退 `limits[]` 中 `window.duration=300` 且 `timeUnit` 含 `MINUTE` 的计数窗口。
- **长周期**：优先 `usages.limit_month_total.used_ratio × 100`，标 `mo`（node 标「月」）；没有月度池才回退顶层 `usage`，标 `wk`（node 标「周」）。因此新套餐旧 `usage` 即使为 `limit=100 / remaining=100`，也不会再误报「周 0%」。
- **月度总池不是 Code 拆分**：`limit_month_total` 是会员共享月度总量；`limit_month_code` 只是其中 Kimi Code 的用量拆分，不能画成第三条独立额度。
- **旧计数字段**：`limit`/`used`/`remaining` 为字符串，`used` 缺失时用 `limit - remaining`；`resetTime` / `reset_time` 都是 ISO8601 UTC 字符串，按 reset 时间升序排列。

**缓存策略**（两个 provider 共用，避免每次渲染打 API）

| 场景 | 行为 |
|------|------|
| 缓存有效（< 60s）且 provider 匹配 | 直接用缓存，**秒回** |
| 缓存过期（有旧值） | 输出旧缓存 + `nohup` 后台 curl 刷新，**不阻塞** |
| 缓存 provider 与当前域名不符 | 同步重取一次（切 provider 是一次性事件，可接受一次性阻塞）；失败显示 `…`，**不展示错配数据** |
| 冷启动（无缓存） | 同步 curl 获取一次（一次性 ≤ 2s），之后靠缓存/后台 |
| API 失败 | 缓存标记 `ok:0`，TTL 降到 15s 以便尽快重试 |

缓存文件：`~/.claude/.statusline-sage-quota.json`（JSON，可手动编辑/删除）。

---

## 套餐识别原理（cc-switch 集成）

模型段会紧贴模型名渲染当前 cc-switch 套餐条目名，组成身份簇：`glm flash echo · glm-5.3[1M]`（套餐名苔浅 `Sage Light`，`·` 烟 `Smoke`，模型名天 `Sky`）。

**数据源与指纹匹配**：读取 `~/.cc-switch/cc-switch.db` 的 `providers` 表（**只读**，`sqlite3 -readonly`，仅 `app_type='claude'` 条目）。匹配键 = 当前生效 token（进程 env → `~/.claude/settings.json` 回落，与限额区同源）的 **sha256 前 8 位指纹**——像 glm flash lastest 与 glm flash echo 这种「同 base_url 仅 key 不同」的条目，只有指纹能区分。指纹命中多条（同一把 key 配了多个条目名）时按固定链消歧：① 条目 `settings_config` 里的 `env.ANTHROPIC_MODEL` 与当前 env 精确相等优先 → ② `is_current=1` 优先 → ③ `sort_index` 最小兜底。

**fail-open**：token 为空（官方登录）/ DB 不存在 / schema 变更 / 文件损坏 / 指纹无匹配——任何异常一律**隐藏套餐名、照常渲染其余区段**，绝不报错上屏。DB 缺失时即使本地缓存仍新鲜也隐藏。

**缓存**：`~/.claude/.statusline-sage-plan.json`（60s TTL，缓存键 = {token 指纹, `ANTHROPIC_MODEL`}，切套餐下一次渲染立即生效）。与 quota 网络缓存相互独立——套餐是纯本地解析，限额接口失败不连坐套餐显示。**token 本体零落盘零输出**，缓存里只有 8 位指纹。

**「全局当前选中」语义**：statusline 是独立子进程，只能看到全局生效 env——它显示的是 cc-switch **当前全局选中**的套餐。切换套餐后，所有会话（包括旧会话）的状态栏都会立即显示新套餐，可能超前于该会话实际使用的模型——与订阅限额区的既有语义一致。

> `statusline.mjs`（node 镜像）与 bash 真源同仓维护，部署时复制到 `~/.claude/statusline.mjs`；形态为「模型 · 套餐」：模型名天 `Sky`、套餐名苔浅 `Sage`。缓存按 session_id 存 `${TMPDIR:-/tmp}/cc-sl-<session_id>.{quota,plan}`（5min TTL）。会话标识同步镜像：`sid <uuid>` 位于 git 段之后、指标段之前（pri 最低，窄终端最先被裁剪；缓存键仍按 `session_id || conversation_id` 隔离）。node 版另用 `COLUMNS` → `/dev/tty` 实测终端宽度，headless 回落 120 列。

---

## 可配置项

编辑 `statusline-sage.sh` 顶部：

```bash
CACHE_TTL_OK=60        # API 成功缓存有效期（秒）
CACHE_TTL_FAIL=15      # API 失败缓存有效期（秒）
REFRESH_DEBOUNCE=30    # 后台刷新防抖（秒），避免每次渲染都 fork curl
GLM_API_TIMEOUT=3      # 后台刷新 curl 超时（秒）
GLM_FIRST_TIMEOUT=2    # 冷启动首次同步获取 curl 超时（秒）
GLM_HIGH=85            # 用量 ≥ 此值 → 朱红
GLM_MID=60             # 用量 ≥ 此值 → 琥珀
PEAK_START=14          # 高峰期起始小时（UTC+8，含）
PEAK_END=18            # 高峰期结束小时（UTC+8，不含）
PEAK_RATE=3            # 高峰期高阶模型消耗倍率（×3，写死：quota API 不返回）
PEAK_MODELS='glm-5\.2|glm-5-turbo'  # 受倍率影响的高阶模型（ERE）；glm-4.x 自动排除
```

`install.sh` 写入的 `padding: 0` 让状态栏贴边紧凑，可在 `settings.json` 改为 `1`/`2` 增加左右留白。

---

## 排障

| 现象 | 排查 |
|------|------|
| 一直显示 `GLM …` / `KIMI …` | API 未通或未配置 token。检查 `~/.claude/settings.json` 的 `env.ANTHROPIC_BASE_URL` / `env.ANTHROPIC_AUTH_TOKEN`；手动测（GLM）：`curl -sH "Authorization: <token>" https://open.bigmodel.cn/api/monitor/usage/quota/limit`；（Kimi）：`curl -sH "Authorization: Bearer <token>" https://api.kimi.com/coding/v1/usages`；删缓存重试：`rm ~/.claude/.statusline-sage-quota.json` |
| 限额区完全不显示 | 当前 `ANTHROPIC_BASE_URL` 不在支持列表（Kimi: `kimi.com` / `moonshot.cn` / `moonshot.ai`；GLM: `bigmodel.cn` / `z.ai`，均含子域），属**预期隐藏**（不发请求）；换到受支持端点即恢复 |
| 限额区 provider 标签不对 | 缓存里存的是上一个 provider 的数据。删缓存即可：`rm ~/.claude/.statusline-sage-quota.json`（正常切换时会自动同步重取，一般无需手动） |
| 套餐名不显示 | 先确认是否属预期 fail-open：token 为空（官方登录）、`~/.cc-switch/cc-switch.db` 不存在、当前 token 指纹在库里无匹配（cc-switch 里的 key 和实际生效的不是同一把）、DB schema 变更。排查：删缓存强制重扫 `rm ~/.claude/.statusline-sage-plan.json`；核对 `sqlite3 -readonly ~/.cc-switch/cc-switch.db "SELECT name, app_type FROM providers"` 里有没有当前 key 对应的条目 |
| 套餐名显示的不是想用的条目 | 同一把 key 配了多个条目名（撞车）时按 `env.ANTHROPIC_MODEL` 相等 → `is_current` → `sort_index` 消歧；在 cc-switch 里把想用的条目设为当前选中、或给它配好 `env.ANTHROPIC_MODEL` |
| 颜色显示为乱码/原始码 | 终端不支持 truecolor。换用 iTerm2 / WezTerm / Ghostty / Kitty / 现代版 Terminal.app |
| worktree 未识别 | git 版本需 ≥ 2.5（`--git-common-dir` 支持）。`git --version` 检查 |
| 渲染偏慢 | 常态应 < 0.4s。若 git 仓库巨大，`git status --porcelain` 会变慢，属正常 |
| 想看 reset 倒计时 | 当前版本未显示倒计时（保持简洁），如需可在 `_render_glm_cache` 加 `nextResetTime` 换算 |

---

## 卸载

```bash
rm ~/.claude/statusline-sage.sh ~/.claude/.statusline-sage-quota.json ~/.claude/.statusline-sage-plan.json
# 从 ~/.claude/settings.json 删除 "statusLine" 字段（或恢复 .bak 备份）
```

旧的 `~/.claude/statusline-avit.sh` / `statusline-command.sh` 不受影响，安装时仅切换引用、不删除。

---

## 致谢

- **[jeongsk/glm-coding-plan-statusline](https://github.com/jeongsk/glm-coding-plan-statusline)** —— GLM Coding Plan 用量查询的 API 接口与数据结构参考
- **[MoonshotAI/kimi-cli](https://github.com/MoonshotAI/kimi-cli)** —— Kimi for Coding `/usages` 接口的官方实现参考（`src/kimi_cli/ui/shell/usage.py`）
- **[stringzhao.life/colors](https://stringzhao.life/colors)** —— Sage 色彩设计体系

## License

MIT
