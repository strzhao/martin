# agent-device（callstack 上游）开源共建手册

> 沉淀于 2026-12-14。目标上游：`callstack/agent-device`。策略主轴 2.0 机制全文（Review → Offer → Pick、品牌姿态红线）仍以 [`hermes-contribution.md`](hermes-contribution.md) §11 为准；本手册只记 `callstack/agent-device` 独有的仓拓扑、上游尺度、PR 门禁、scrub 红线与 v1 手动通道。

---

## 1. 三仓拓扑（单克隆多 remote）

本地只有一个克隆 `~/workspace/agent-device`，挂四个 remote：

| remote | 指向 | 角色与红线 |
|---|---|---|
| `origin` / `private` | `git@github.com:strzhao/agent-device.git` | 私有正本（对外入口 `raven device` / `@music/agent-device`）；含私有 overlay，**绝不作为上游 PR 基座** |
| `fork` | `git@github.com:strzhao/agent-device-upstream.git` | 向 Callstack 提 PR 的自有 fork；所有社区分支只推这里 |
| `old-origin` | `https://github.com/callstack/agent-device.git` | 上游只读基准；开工前 `git fetch old-origin --prune`，上游分支一律基于 `old-origin/main` |
| `glab-base` | 公司内网仓 | 与社区共建完全隔离，禁止交叉引用 |

**关键铁律**：私有 `main` 相对上游存在独立提交与滞后（可能差数百 commit 及目录重组，如 `src/commands/` 迁入 `packages/command-surface/`），**绝不能把私有提交直接 cherry-pick 到上游 PR**——必须基于最新 `old-origin/main` 净室重写。

---

## 2. 上游画像与维护者尺度

`callstack/agent-device` 是强工程化、AI-native 仓：根目录 `AGENTS.md` 为任务路由表，架构决策走正式 ADR（`docs/adr/README.md`），Issue 写作契约在 `docs/agents/issue-tracker.md`，PR 与评审标准在 `docs/agents/pull-requests.md` / `docs/agents/review.md`。

**Issue #4318 协作约定（维护者 `@thymikee` 定调）**：
- **在途槽位**：同时 open 的 PR 控制在 **~5 个以内**，不批量冷投。
- **三类分级**：
  - **A 小修 / 文档**：明确缺陷或边界修复，验证充分可直接提 PR；
  - **B 设备/平台路径变更**：CI 无真机覆盖的改动（如物理 iOS / HarmonyOS），必须在当前 head 跑真机实测并提交 `docs/evidence/<name>.md`（设备、构建、命令、原始输出）；
  - **C 新命令与新 flag（Design-first）**：**先开短 Issue 定设计**（use case、smallest version、CLI/Client 示例、completion conditions、开放设计问题），拿到维护者方向后再写代码，不要直接抛大 PR。

**`@thymikee` 审阅红线（历史合入/关闭 PR 实证）**：
- **反运行时启发式**：不在 daemon/runtime 里塞启发式告警、工作流说教或硬编码业务字典（先例：#4286、#4294 被拒）；核心提供干净、正交、可组合的底层原语，筛选与领域知识归调用方/docs/skill。
- **远端 daemon 一致性**：新返回体/新产物必须对远端 HTTP daemon 同等成立（先例：#4291 反复返工、#5283/#5528 分页读设计）。
- **单关注点与体量闸**：`docs/agents/review.md` 约 **700 净生产行 / 3 kB npm 增量** 触发独立 smaller-design 审视；单 PR 净改动尽量收在 250–500 行内。
- **零默认路径回归**：新选项默认不改变既有行为、不引入默认依赖、不拖慢热路径（如 liveness probe）。

---

## 3. PR 质量闸（8 项必过）

在基于 `old-origin/main` 的隔离 worktree 里完成开发并 `pnpm install --frozen-lockfile && pnpm build` 后，逐项过闸（禁 suppress、禁加 allowlist 绕门）：

1. **格式、Lint 与类型**：`pnpm format`（全仓 oxfmt）、`oxlint --deny-warnings`、`tsc -b`。
2. **分层与包边界**：`pnpm check:layering`（只扫描已跟踪文件——新增文件必须先 stage/commit 再信结果，0 违规）。
3. **死代码与复杂度**：`fallow audit`（0 死导出、圈/认知复杂度达标，通过拆函数根修，不加抑制注释）。
4. **Eager-closure 预算**：`eager-closure-budgets`（`packages/contracts` / `packages/command-registry` 不得无故新增运行时 import 边；纯类型一律 `import type`）。
5. **CLI Flag 与 Help 守卫**：新增 flag 按 `docs/agents/cli-flags.md` 闭环登记（含 `projectConfig`/`recorded`、`flagsByAction` 严拒未读选项、`optionField()` 单源 prose、`scripts/integration-progress-model.ts` 分类），并守住 `cli-help-first-screen` 首屏 30 行预算。
6. **协议、MCP 与文档生成门**：`check:daemon-wire-compat`、`check:mcp-metadata`、`check:command-docs`、`test:integration:progress:check`。
7. **提交级全量受影响门禁**：commit 后跑 `pnpm check:affected --run --head <sha>`，拿到 `exactCommit=true` 回执写进 PR body。
8. **PR Body 与实证门**：正文 **<250 words**，须含 `## Summary`、`## Before / after`、`## Validation`（tested SHA + 命令结果 + 实机/模拟器证据或未测说明），无 agent tag。

---

## 4. 内网与私有 Overlay Scrub 红线

任何对外内容（Issue、评论、commit message、PR diff、PR body、`docs/evidence/`）发前必扫，**必须 0 命中**：

- 私有入口与包名：`raven device`、`@music/agent-device`、`docs/private-overlay.md` 私有规则系；
- 内网与个人私有标识：`glab-base`、公司内网域名/仓库、内部业务 App/仓名（如 `little-bee` / `harmony-space`）、个人设备名与真实硬件 UDID；
- 非英文正文与冗余签名：上游 Issue/PR/代码注释全英文，不夹杂中文注释或无意义客套。

建议投前一行校验：
```bash
python3 -c '
import re, sys, pathlib
t = pathlib.Path(sys.argv[1]).read_text()
hits = re.findall(r"raven|@music|glab-base|little-bee|harmony-space|stringzhao", t, re.I)
cjk = [c for c in t if "一" <= c <= "鿿"]
assert not hits and not cjk, f"SCRUB FAILED: {hits=} cjk={len(cjk)}"
print("SCRUB CLEAN")
' <draft-file>
```

---

## 5. v1 手动通道（operator 未接）

`agent-device` 共建尚未接入自动 operator 巡检，当前走 **L2-B 实时会话手动通道**（所有对外发布必须经用户明确确认，并在执行后立即落 `approved.log` 台账）：

### 5.1 建 worktree（⚠️ 勿用 `forge.sh init`）

`scripts/contrib/forge.sh init` 硬编码了 `fetch origin` 与 `origin/main`——在 `~/workspace/agent-device` 中 `origin` 是**私有仓**而非 Callstack 上游，直接调会污染上游分支。手动基于 `old-origin/main` 建树：

```bash
git -C ~/workspace/agent-device fetch old-origin --prune
git -C ~/workspace/agent-device worktree add \
  -b forge/<slug> \
  ~/workspace/agent-device/.claude/worktrees/<slug> \
  old-origin/main
```

（若要登记进 `contrib-data/inventory.json`，可再补跑 `scripts/contrib/forge.sh register <slug> --branch forge/<slug> --sha <head> --base <old-origin-sha> --domain repo:callstack/agent-device`。）

### 5.2 发布 Issue / 评论（L2 确认 → 发布 → 回读 → 落账）

```bash
gh issue create --repo callstack/agent-device --title "<title>" --body-file <draft.md>
gh issue view <N> --repo callstack/agent-device --json body,url   # 投后回读核验
bash ~/workspace/martin/scripts/contrib/l2_ledger.sh record \
  --kind other --issue <N> --channel "realtime" \
  --domain agent-device-contrib \
  --approval "<用户明示原文>" \
  --branch "callstack/agent-device#<N>" \
  --url "https://github.com/callstack/agent-device/issues/<N>" \
  --summary "<一句话摘要>"
```

### 5.3 发布 PR（唯一受控入口：`l2_ledger.sh publish`）

```bash
bash ~/workspace/martin/scripts/contrib/l2_ledger.sh publish \
  --worktree ~/workspace/agent-device/.claude/worktrees/<slug> \
  --branch forge/<slug> \
  --title "<conventional title>" \
  --repo callstack/agent-device \
  --remote fork \
  --domain agent-device-contrib \
  --issue <N> \
  --body-file <pr-body.md> \
  --approval "<用户明示原文>"
```

机械闸护栏：`publish` 在目标仓非 `NousResearch/hermes-agent` 时**强制要求显式 `--domain`**，并在 `push` 前拒绝任何指向目标上游仓（如 `callstack/agent-device`）的 remote。
