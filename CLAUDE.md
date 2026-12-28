# martin — Hermes Agent 操作目录

通过 Claude Code 管理和操作 Hermes Agent 的工作目录。

## ⚑ 核心原则：治框架，不治现象

**用户是 Hermes Agent 的核心维护者。** 任何问题/现象的分析与解决，**优先作用于框架本身，而非问题本身**：

- 先定位根因在框架哪一层（agent loop / 工具 / 网关 / 压缩 / 记忆…），把缺陷修在源码 `~/workspace/hermes-agent/`，再顺手解决眼前这一例——而不是反过来打补丁绕过。
- 看到一个 case，默认问「框架怎样才能让这类 case 不再发生 / 自动恢复」，而不是「这一个怎么救」。
- 仅当框架修复成本极高、或纯属环境/配置偶发时，才退而只处理个案；事后仍记一笔待修。
- 修复落到框架后，同步评估是否值得提 PR 回馈上游（见记忆 [[hermes-contribution-followups]] 的贡献红线）。**09-19 定形**：框架修复即上游候选——修复按 forge 标准成形（单关注点/基于 origin/main/测试/mutation 自证），本地先用，完成后 register 进 contrib inventory（`forge.sh`），由 operator 班次按四问评估路由（根因归属/上游已知/RED-GREEN/值得否，见 contrib-operator SKILL §3.8）。

一句话：**根因进框架，个案走兜底。**

## hermes 外发消息规范（先 AI 整理，后推送）

用户 2026-09-05 拍板：**任何经 hermes 推送到微信等渠道的消息，禁止脚本直推原始输出**（事件转储、rq-id 列表、日志行、exit code、命令回显等——用户读到无法理解）。所有外发载荷必须先经 AI 整理成人类可读摘要再发：

- **三段式结构**：发生了什么 → 为什么与我有关/多重要 → 建议我做什么（或明说无需动作）。技术标识（rq-id / PR# / issue#）只作引用锚点，不当正文。
- **职责分层**：脚本（notify.sh 等）只负责收集、去重、限额、排队（events.jsonl / ready-queue 账本）；「组织语言并推送」必须由 AI 完成（hermes 带 agent 的整理步骤，或 claude -p 摘要层）。不经 AI 的直推通道按框架缺陷对待、列入改造。
- **审批卡豁免（用户 09-05 确认）**：L2-A 审批卡走规范化模板、**不经 AI 整理**——结构化本身就是高效消费。它是本规范的设计标杆（自解释 + 决策就绪：动作选项 / 链接 / premises 齐备），机械性告警改造时向此形态对齐。
- **存量改造（09-05 已落地）**：contrib-watch `notify.sh` 已按本规范重写——机械事件（premise-dead/own-pr/budget）走脚本模板卡、叙事事件（pipeline-failure 等）走 `claude -p` 摘要层（失败挂账重试，永不降级 raw dump）、事件带 `channel` 字段做渠道隔离、空卡守卫防空推。详见 contrib-data/README.md「告警推送两级渲染」。

## harness 工程原则

开发/修改 hermes 任何子系统（agent loop / permission / compact / hook / streaming / mcp / skill / memory 等）前，**先读 [`harness-engineering-principles.md`](harness-engineering-principles.md)** —— 提炼自 `learn-everything` 14-artifact harness 教程（以 Claude Code 为参照系）。**顶部 AI First 元原则先读（10-18 立）：只输入模型推不出来的（环境事实+目标/视角），约束密度随不可逆性增长，原则要短规则会腐烂——harness 十原则只在确认要建机制之后接管。**核心四条：**① 正交架构**（新子系统不改旧的，接入前问"能否零改动")；**② 模型不可靠**（安全/隐私/cardinality 机制层强制，不靠 prompt 自律）；**③ 软契约**（约束写 prompt/类型，不 runtime throw；仅数据损坏/安全才硬约束）；**④ context 经济是 KPI**（cache 命中 + 双轨注入 stable-prompt/dynamic-attachment + 双层去重 LRU/Session-Set）。文档含 AI First 元原则 3 条 + 10 条通用原则 + 27 条反模式 + 14 子系统速查表。配合 [[hermes-contribution-followups]] 的 sweeper 红线食用。

## skill 开发规范

**新建、修改、评审任何 SKILL.md 前**（`.claude/skills/`、`skills/`、`~/.hermes/skills/` 及 profile skills），**先读 [`skill-authoring-guide.md`](skill-authoring-guide.md)** —— 提炼自 Anthropic 官方 Skill authoring best practices（2026-09-13 入库）。核心五条：**① context 是公共财**（简洁至上，只写 Claude 不知道的）；**② description 是唯一选择器**（三人称 + 做什么 + 何时用 + 触发关键词，name 自描述）；**③ 自由度分级**（约束密度匹配任务脆弱度：越脆弱越低自由度）；**④ 渐进披露**（正文 <500 行、引用一层深、SKILL.md 是目录不是全书）；**⑤ 先评测后写作**（eval-first + Claude A/B 观察，以队列内最弱模型为验收基准）。文档含 workflow/feedback loop/template/examples 五种结构模式速查、带脚本 skill 纪律（solve-don't-defer / plan-validate-execute）、反模式表、交付前 checklist、本仓 skill 资产分布与范式参照。

- **评价 agent / AI 流水线 / prompt / skill 是否 AI First、AI Native，或识别规则过拟合、机制过重时** → 用 [`.claude/skills/evaluating-ai-native/SKILL.md`](.claude/skills/evaluating-ai-native/SKILL.md)（独立重构再比较；真实判例按需读 `references/cases.md`）。

## hermes 开源共建

参与 `NousResearch/hermes-agent` 共建时，**先读 [`hermes-contribution.md`](hermes-contribution.md)** —— 沉淀了被合入 PR 画像、kshitijk4poor 打法逆向、sweeper 机制（含 09-02 AI farm 生态侦察）、sweeper 红线、邮件时滞坑、**策略主轴 2.0 全文**。具体 PR 进度见记忆 [[hermes-contribution-followups]]。

**agent-device（callstack 上游）共建**：参与 `callstack/agent-device` 共建（issue/PR/上游合并）前，**先读 [`agent-device-contribution.md`](agent-device-contribution.md)** —— 三仓拓扑、上游画像（AI-native、正式 ADR 流程）、PR 质量闸 8 项、内网标记 scrub 红线、v1 手动通道（forge.sh + l2_ledger.sh `--domain agent-device-contrib`；operator 未接）。策略 2.0 机制全文仍以 hermes-contribution.md §11 为准。

### 策略主轴 2.0（2026-09-02 拍板）：review-first，让维护者做 pick

**背景**：上游已是 AI agent 贡献农场生态（自锚打包/消防 hose 竞速/issue 农场三种架构，issue→PR 以小时计、单账号日发 7 PR）；09-02 实证 8 个当日抢坑 PR **零合入** → **anchor ≠ merge，分钟级占坑竞速不参与**（SLA=当日内+决策质量；唯一例外=深水区+独家证据域）。而该仓库有成熟的三代收敛文化（erosika #83500 → kshitij #85452 → teknium #99375/#100916，模式=从 PR 池 cherry-pick 保署名收编）；我方 #86622 即被动验证：Teknium 亲手 salvage 我方 3 个可剥离 commit 合入 main。

**主轴**：**高质量 review 是渠道，可 pick 的 commit 库存是资产，被 pick（graph 亮灯）是终极产出。**

**⭐ commit 进仓优先原则（2026-09-05 用户拍板，服务于 Review → Offer → Pick 单主线）**：一切贡献动作的**第一 KPI = 我方 authored commit 进入上游 main**（直接 merge 或被 pick，署名保留）。执行含义：
- 每个贡献动作立项时先回答「这次动作产出/推进哪个可进仓的 commit」；答不出就调整形态，直到答得出
- evidence review **有货必带 offer；没货默认造货**（forge 立项 ≤20min 基准）——第一 KPI=commit 进仓，review 里提供我方 commit 是高姿态的合理做法，因没货错失合并窗=颗粒无收（#106199 教训）。**质量靠建设能力，不靠硬凑**（反 slop：#103650 教训）——造不出合格件就发纯 review 并记欠账，不塞劣质 offer；`none` 仅限真不可造（需维护者拍板/schema 级/域外），note 写硬理由（09-11 用户二次拍板定稿）
- 本地库存持续按「单关注点 + 可剥离 + mutation 自证 + 基于 current main」标准锻造，保持随时可 offer 状态
- 纯观察/纯评论且不推进任何 commit 的动作要占少数；连续多个无 commit 产出的动作 = 形态报警（goods-drought 置顶复检：none 硬理由可翻案的补造）

**Review → Offer → Pick 单主线（2026-10-27 用户拍板）**：不再抢新 issue，也不为抢坑独立开 PR；只做高质量 review，review 真发现缺口再准备代码，我方 PR 只作为可 cherry-pick 的代码载体。两个连续动作：
1. **evidence authority** —— 生产取证型 review/评论，主载荷是执行级实测、mutation 自证和 file:line receipts
2. **cherry-pick invitation** —— review 真发现缺口时，按 #86062 模式 offer 单关注点 commit（fork sha + authorship 保留；措辞**排序推荐不并列**：lift 保署名=显式首选 → absorb 须点名 Co-authored-by → follow-up 兜底；禁对称句式）；造不出合格件就纯 review，不硬带

**review 红线（COI 防御）**：主载荷必须是对维护者的验证价值（file:line receipts + mutation 自证）；自己的 PR/commit 只在缺口驱动场合出现；**每周深检预算 20 个**（09-19 拍板，账本 budget.json 为准；量放宽但单条标准不降——COI 防线在 rubric 门槛 + premise 复验），其余新 PR/issue 只内部研判不发帖——不做全仓免费 QA。筛选 rubric：域契合 × 合入临近度 × 独家弹药 × 可收敛性 × 作者质量史。**漏斗度量：review → adoption → pick → 关系信号（@提及/直接 ping）。**

**任何对外动作落地前过 `/contrib-preflight`**（hermes-contrib-strategist agent）；对外动作走 L2 闸门（会话内批准/微信审批 + approved.log 台账）。存量可 pick 库存（#96472/#85548/#75771/#75453/#65794 + #86062 内 1d0e71e822）台账见 hermes-contribution.md §11。

**邮件检查阶段（2026-09-07 上线）**：run-watch 每小时在 scan 后新增阶段 1.5——`mail_gate.sh` 零 LLM 采集（himalaya 只读拉 INBOX 未读 GitHub 通知，to/主题双分流 + `[GitHub]` 账号类排除，`mail-cursor.json` 增量，**首启只定位不回灌存量**；QQ IMAP 坑：查询严禁带日期条件会服务端超时、`message read` 必须带 `-p` 否则自动置已读）→ 有 pending 才唤 `claude -p "/contrib-watch mail"` 三通道研判：**auto**（流水线内动作：own-pr-activity event/入队）、**important**（`mail-needs-user` event → flush AI 摘要层推微信，受每日 3 条告警硬闸——用户拍板「只推重要的事，宁进简报不进微信」）、**routine**（进当日 briefs）。研判成功才 `--commit-cursor`（拨游标+清 pending 消费闭环），失败下轮重研判（event --key 幂等）。私有邮件不碰；邮件只是信号源，状态断言以 gh 实查为准（hermes-contribution.md §9）。

**lane 模式接入（2026-09-07 实施；09-08 lane 改造，详见 [`hermes-lane-protocol.md`](hermes-lane-protocol.md) §8）**：contrib 域 lane 现状——①`contrib` profile（hermes worker，只读研判专家：premise 复验/状态核查/报告解读；gh 只读红线，SOUL.md 含 hermes-contribution.md 知识源路由）；②own-PR 执行走 **coder lane 全自动**（09-08 起，`contrib-cc` lane 已下线：execute.sh own-PR 已批分支自动建 coder 卡，dispatcher spawn worker 驱动 claude -p 完成 push fork + gh pr create，rq set executed 由 worker 收尾）。escalate 审批项**不建卡**（消费者是用户非 worker，防双消费）。流水线主链与三路 L2 审批全部原样保留。

### 机会流水线 contrib-watch（09-13 起 AI Native operator 形态）

contrib 域共建由 **operator** 运营（09-13 晚换座）：operator = **default profile 的 agent cron**（`3e5c6e23e260`，`--skill contrib-operator`，kanban 原生外部 actor 全权看板操作；**11-06 起省 token 三件套**：①计划班降频 `2 8,10,12,20,22 * * *`（每天 5 班，13-20 点黑窗，用户拍板）+ 挂 `--monitor-script shift-gate.sh` **空班守卫**——journal 未收口/rq 活跃/triage 列非空/watch 到期才唤 agent，否则 monitor hash 抑制零 LLM（框架语义见 `hermes-agent/cron/monitor.py`；回退=`--monitor-script ""`，已演练）；②机械面拆独立 no-agent job `fc27c28e948b` 每小时 :07 承载 contrib-flush.sh（notify flush + watch-due 巡检）——**守卫静默不影响机械 tick**；③感知岗哨 `30c8e3680962` monitor 批量化（`sentry-monitor.sh` v2）：<5 条且最老 <120min 输出恒 none 零唤醒，攒批/超龄才唤，stall 240min 兜底），宪法真源 = `deploy/contrib-operator/SKILL.md`（**11-06 渐进披露拆分：230KB→42KB 核心 + `references/` 六文件按需读**，部署双点：`~/.hermes/skills/github/` + contrib profile；改真源后 `cp -R` 双点含 references/ + `/usr/bin/diff -r` 自证——**PATH diff 被 OpenHarmony toolchain 遮蔽恒 rc=0 假绿，勿用**）。班卡/心跳脚本/收口与唤醒钳夹均已退役——operator 以 cron agent 身份原生执行全部编排动作。六节点 感知→分诊→造→过闸→守候→学习 全 AI 主导；代码只做钳夹（L2 闸/预算/心跳/watch-due 唤醒）+ 三账本（看板/approved.log/ops-journal）。

- **排查入口**：operator 行为 → `contrib-data/ops-journal.md` + contrib board 班卡；架构宪法与迁移史 → [`contrib-ops-ai-native-design.md`](contrib-ops-ai-native-design.md)
- **能力面**：新命中→[sig] 卡分诊三路（出手/[watch]/放行）；造货走 forge+coder lane（配方见 contrib-operator SKILL §4.3）；深检走 kanban swarm+`--resources deepcheck:global`；对外动作一律 L2 提案（agent 起草链落笔）；**GitHub 通知门（09-21 定形，mail_gate 退役后重建）= 主通道 gh notifications + mark-read 消费闭环（域内白名单 hermes-agent/zai-feedback 外一个不碰）、himalaya 兜底、堆积>50 告警 → SKILL §4.4**
- **旧的五段骨架（run-watch/scan_gate/mail_gate/deepcheck 快车道等）09-13 退役删除**，git 历史可溯；本日最高实证：#109641 感知→深研→forge→L2-A→PR #109758 单日全链闭环

### 快车道与 L2-A 微信审批环（09-04 上线）

及时性数据实证（#102413 probe 7h 作废 / #102700 建议 build 后 2h 被占）后，contrib-watch 加了快车道：**闸门已反转为黑名单**（09-04；09-09 修订：kanban 移出黑名单——用户 kanban 重度使用，只排除 desktop/dashboard 等零契合域，其余 issue 全部进 LLM 研判——token 充裕；PR 仍走每日 08:07 停滞雷达，不做小时级全量分析）。scan/radar 把「验证成本已付清、只差 L2 批准」的项写入 `contrib-data/ready-queue.json`（唯一写入口 `scripts/contrib/rq.sh`，含 premises/ammo/score/状态机）。**深检触发双通道：run-watch 每小时尾部快车道（候选即出即检，nohup 后台）+ launchd 09:37 兜底窗口**，对预算内 top1 自动跑三轮审（strategist preflight + fresh-context 红队，两次独立 `claude -p`，文件版次传递），成稿落 `contrib-data/pending/` → tunnel 只读 URL → `hermes send` 推微信 🟡 审批卡（深检配额周/日均 30，09-04 用户拍板放宽——token 充裕，配额已非节流而是**告警线：候选项因配额不足排队时微信通知用户**；账本 `budget.json`；probe 车道单轮 strategist 免红队、不占深检预算）。告警（自有 PR 获维护者互动/merge 灯、probe premise 死亡、流水线故障、配额告罄）走 `events.jsonl` 聚合推送，非审批类日 ≤3（**09-05 起推送载荷必须过 AI 整理层，见「hermes 外发消息规范」——notify.sh 脚本直推属待改造存量**）。用户微信回「批/改/否 #rq-id」由 hermes 侧 `~/.hermes/skills/github/hermes-contrib-l2/` skill 处理：TTL 复验（issue 存活/占坑/premises 抽验/近 5 评论信号）→ gh 落弹 → approved.log（L2-A）→ 回执；48h 无回复由 hermes cron（09:17 no-agent）搁置+晨间对账。

**纪律守恒（升级不降级）**：①草稿与微信推送是 L1（本地渠道），**发出（gh 写）永远过 L2**——微信批准（L2-A）与会话内明示（L2-B）等效，执行前都查 approved.log 去重；②**所有对外草稿必须过 strategist preflight** 才能进 awaiting-approval；③own-PR 的 push/gh pr create 由执行方执行需 `allow_own_pr_push=true`（09-08 lane 改造起已置 true、语义=急停总开关：true=已批后建 coder 卡全自动执行，false=不建卡只发事件退回人工路）。会话内随时 `scripts/contrib/rq.sh list` / `budget status` 查看队列与预算。首周 `notify_dry_run=true`（只打印不真发），演练闭环确认后再关。

**L2-A 短码审批链（09-05 立项；~~暗 launch 未启用~~ 09-07 探查实证已实际启用：config `approval_interactive:true` + `auto_approve:true`+`auto_approve_min_score:12` 已在，`com.stringzhao.approval-collect` 已装载运行，notify-state approvals 计数为证；CLAUDE.md 此前的「未启用」记载系文档滞后）**：审批卡带 `?key=<短码>` 链接 → tunnel 审批页点选批准/否决/需修改（短码自动回填，零打字）→ launchd 90s 轮询收集 → 确定性执行链投递。编排实现在 [`scripts/approval/`](scripts/approval/README.md)（collect.sh + execute.sh + plist；**plist 刻意不入 launchd，装载是人工步骤**）；页面与判定层在 tunnel-cli 仓（`drops approve`/`drops decision` ≥1.8.0）。开关 = `config.json` 增 `"approval_interactive": true`（缺省 false = 旧文本卡路，**当前真实 config 未加此键**）；微信文本回复降级路（hermes-contrib-l2 skill）全程保留，两路共用 rq 状态机互斥（collect 先 `set approved` 占坑防重复消费，verdict 是第二跳）。沙箱全链测试零真实外发：`bash scripts/approval/tests/run.sh`。

## hermes 多域 COO 架构（kanban + profiles，2026-09-06 立项）

用户拍板方向：四域各一个 profile（**面向场景设计专家，能力组合走 skill 层**——task 行有独立 skills 列可按任务挂载；拆 profile 的唯一正当理由是权限/身份/爆炸半径边界，不是能力复用）。四域 = contrib（开源共建，暂维持脚本流水线）/ ops（产品运营）/ life（生活助理，dogfood 首选）/ hkstock（理财专家，**09-08 立项落地；09-11 晚 2.0/2.1/2.2 三连改版**：持仓全港股五仓、以用户为锚——核心产出=组合观点列表（每仓动不动+教学式原因+新买入候选行，免责套话全废）；数据层 `hkstock-data/holdings.yaml`（gitignore，未知值保留 null、区分未核实与真实在途 + **watchlist 关注池：AI+存储方向**，09-12 用户指定重点盯）+ `hkstock-data/investor-profile.md` 画像单一真源 + 历史研究库（仅按需回查，不作当前指令） + 校验器 `scripts/hkstock/validate_holdings.py`；推送链=wake-only（机器黑话直推已禁）+ 08:45 投递看门狗补发；现行研究员 `deploy/hkstock/morning-brief/SKILL.md`（历史 `hkstock-advisor-design.md` 不生效）；盘前简报/持仓问答/组合研究；单 profile 无 cc lane，见 `hermes-lane-protocol.md` §7.1）。微信单入口 `/kanban create` → triage → 人工路由（dogfood 期 `auto_decompose: false`）→ dispatcher 按 assignee=profile spawn 隔离 worker → 终态事件自动推回微信。第五 profile **coder**（2026-09-08 立项；**09-17 v2.0 剃刀收敛**——AI First/KISS：lane 宪法收敛到 `~/.hermes/profiles/coder/SOUL.md` 18 行（身份+目标+发车配方+环境事实），claude-run 执行手册退役、卡型配方归卡面（own-PR=execute.sh 模板/forge=contrib-operator SKILL §4.3/鸿蒙=卡面）、机器闸撤除（约束=卡面配方+远端 protection）、卡粒度姿态入 kanban-orchestrator「默认一张卡跑完，拆卡唯一理由=并行缩短墙钟」；引擎唯一 = claude，worker 循环陪跑到 state.md phase=done；首卡 dogfood t_8dac049d 全链 167min 单轮跑通并逮到生产构建雷，详见 `hermes-lane-protocol.md` §10 v2.0），验收后交付——卡面没写的对外动作默认不发生（默认只 commit），per-profile 并发上限 10、全局 `max_in_progress: 10`（09-16 拍板对齐；各卡独立 worktree 物化无文件竞争）。

**已落地（第 0 步加固）**：`~/.hermes/config.yaml` kanban 段已显式设 `auto_decompose: false`（#49638 事故路径，每 tick 重读即时生效）、`max_in_progress: 2`（macOS 无 MemTotal 内存推导回落无界，必须显式封顶；watcher 启动时读取，需 gateway 重启生效）、`default_assignee: "default"`。实态：dispatcher 在跑（60s tick 单例锁）、kanban.db 全空零历史、微信 `/kanban` 无平台限制可用、`kanban-worker`/`kanban-orchestrator` skill 已装。v1 成熟度中高（孤儿卡 reconcile/僵尸回收/per-profile 并发上限齐备）。

待办：~~gateway 重启使 max_in_progress 生效~~ ✅ → ~~life profile dogfood 全链~~ ✅（smoke 卡 + 微信自然语言派单全环 09-06 23:22 跑通：派单→建卡→life worker 55s→notifier 唤醒微信 agent 推回）→ 压测微信推送并发（[[hermes-weixin-rate-limit]] TTL 老问题会放大）→ ops 跟进 → contrib 迁移评估。

**life profile 已配置（09-07）**：SOUL.md 重写为生活助理（三大主场+kanban worker 准则）；修复 clone_honcho_for_profile 对 self-hosted Honcho 静默失效 bug（life 本地 honcho.json 独立 aiPeer，workspace 共享）——**此 bug 是贡献候选，在 evidence authority 域（state/记忆方向），待入 contrib-watch 台账**。遗留：①profile 级 cron 需 multiplex gateway 或独立 gateway 才触发；②用户自装 skill（dianping-*/travel-planner）不随 hermes update 同步到 profile，需手动拷贝。

**UX 层（2026-09-06 补）**：default profile 的 `toolsets` 已加 `kanban`——微信里用**自然语言派单**（「派给 life 做 X」），agent 调 `kanban_create` 工具建卡并自动订阅当前微信会话（`_maybe_auto_subscribe`，`kanban.auto_subscribe_on_create` 默认 True，热加载无需重启），worker 终态自动推回微信。`/kanban create --assignee` 裸命令只是管道层/调试入口。smoke 卡 t_797cfe76 已验证主链（life profile worker 21s 完成）。

**执行规范全文 → [`hermes-lane-protocol.md`](hermes-lane-protocol.md)**（lane 模式协作手册：分工口诀「能写成 SOP 的→真 profile，每次都要重新想的→`<域>-cc` lane」、建卡规范、CC claim 动作流、五条红线、并发安全模型、**新 profile 创建 SOP——后续每个 profile 必须按此落 lane 配置**、contrib 薄适配方案、源码锚点表；09-08 lane 改造：cc lane 模式降级为可选，contrib-cc 先例下线、自动化优先走 coder lane）。核心三条：①CC 路径 = control-plane lane 消费者（assignee=不存在的 profile 名，dispatcher 永不 spawn，停 ready 等 claim——**但此形态已降级为可选，能用真 profile+claude -p 自动化的不落 cc lane**）；②CC 会话**永不跑 `hermes kanban dispatch`/`daemon`**；③产物回流三层 = comment / attach / complete --summary --metadata。

**hkstock v2 数据优先私人研究员（2026-11-14）**：晨报、周六复盘、持仓问答、基金/股票比较、建仓调仓分析、新机会探索 → 看 [`deploy/hkstock/morning-brief/SKILL.md`](deploy/hkstock/morning-brief/SKILL.md)；默认只读真实画像与 `~/.hermes/hkstock-data/holdings.yaml`（2026-12-28 迁出仓外，仓内同名路径只是 symlink），公开数据按需取，历史 thesis/context/plans 只作研究资料。旧 output-contracts、research_guard、brief_guard、固定 thesis 工作流和指数档位信号已退役；周六只运行 `93c0f3842f1c` 一次组合复盘。

**外部作者/视频召回（2026-11-27，仅按需兜底）**：公司披露与产业原文仍有缺口、需要研报或产业视频定位线索时 → 看 [`deploy/hkstock/morning-brief/references/external-analysis.md`](deploy/hkstock/morning-brief/references/external-analysis.md)；未回原始资料复核的作者数字不入事实层，不新增 cron 或默认推送。

## 开源项目运营（oss-ops）

运营 strzhao 名下开源项目组合（ai-todo 打样 → 组合铺开 → 内容引擎 → 发布脉冲）时，**先读 [`oss-ops.md`](oss-ops.md)** —— 沉淀了审批分层红线（L1 全自动只读；**一切对外动作 = L2，无 L3**，按场景走两路：**L2-A 异步路** Hermes 发起→微信审批、**L2-B 实时路** Claude Code 会话内用户明示即执行、不走微信不等时间窗；两路共用 approved.log 账本，preflight 与反 slop 不豁免）、渠道规则事实核查（Topics 自设 / dev.to API 可全自动 / awesome-claude-code 14 天门槛已满足）、9 仓组合台账与 ai-todo 打样 playbook；**一次性预批动作（投稿/PR）要推迟到未来日期执行时用 §8.1 的 cron 三件套配方**（`--repeat 1` 自删 + 成功静默失败才推微信，10-17 沉淀）。双 COO 分工：Hermes Agent 承担异步日常执行（每日巡检 cron + `~/.hermes/skills/github/oss-ops/` skill），martin 侧 Claude Code 承担实时合作运营 + 上下文工程 + 打样质量件 + pre-flight 审视（`/oss-preflight`）。动态进度见记忆 [[oss-ops-progress]]。

## 温故卡 AGC 运营（flashcards，2026-09-16 立项）

hermes AI 全权接管温故卡（appId `6917615875709812574`，包名 `com.stringzhao.flashcards`）AGC 上架后用户运营，宪法两条：**AI first**（无阈值告警/无审批闸/无格式模板——给 AI 的是读者/目标/视角，不是规则清单；首版规则式 prompt 推出的日报带运维黑话+数据矛盾未对账，改视角式后 dry-run 验证）+ **KISS**（形态 = 1 cron + 1 skill + 1 数据目录）。**每周三 21:23 cron「温故卡运营日报」**（job `34694c9ccf3c`；**11-06 起日报改周报 + 挪 deepseek-flash 池**——同批：AI 日报 `dcafb7ead4f8` 改周一 09:00（**11-16 已关停**，见记忆 [[content-newsletter-lines-shutdown]]）、hermes共建日报 `638c5c716ca1` 改周五 22:00，三 job 全 pin deepseek-flash 卸 glm lastest 池；历史坑备查：不 pin 的 job 名字含「glm」会命中 hermes providers.py zai overlay 读陈旧 `GLM_BASE_URL` 报空流，deepseek 名不含 glm 不触发，pin 显式 provider 即免疫；计费铁证口径：state.db session_model_usage 真锚 = `billing_base_url`）按 **hm-ops skill**（真源 `~/workspace/harmony-space/tools/hm/skill-template/hm-ops-SKILL.md`，双点部署 `~/.hermes/skills/harmony/hm-ops/`，改真源后 cp + cmp 自证；prompt 真源 `flashcards-data/prompt.txt`，改后 `hermes cron edit --prompt` 同步）执行班次。**两类产出两种读者**（v3 核心设计，防「工作日志直推微信」）：给委托人的微信简报=最终输出（结论先行/纯文本/零运维细节，有无可拍板事项直说）；完整工作日志落 `flashcards-data/daily/`。**全自动回复评论**：`hm reviews reply`（六域唯一 write 非 hardStop，实发前 dry-run 自检）；审计真源 `~/.hm/audit/`（CLI 机制落盘）；冷启动无料日 `[SILENT]`（渠道静默哨兵）。运行时产物 `flashcards-data/`（gitignore）；口径 SSOT 在 harmony-space `docs/post-launch-data/`；D4 边界=capabilities 里 `hardStop==true` 清单 + `opencli agc growth-open`（不在授权内，skill 引用机制不枚举命令名防漂移）。**首跑实证（2026-09-16 凌晨）**：全链通、真实数据回流（13 装/12 新用户/2 活跃）；同日按视角式改造 v3 并 dry-run 验证。

## Hermes 可观测性消费（观测栈已退役 2026-09-19）

~~`hermes forensics`~~ **已不存在**（observability-stack 分支退役、main 直营，用户拍板不维护）。排查 hermes 异常（消息没发、说一半断、疑似限流、定时任务没跑）：`hermes logs` / `hermes doctor`（**勿带 --fix**，会改行为默认值）/ 直接看 `~/.hermes/logs/`（cron 日志走 agent.log 单写的坑仍在：gateway.log 查不到 cron 日志 ≠ 没发生）。历史决策树与 events.db 数据字典存档于 [`hermes-observability-guide.md`](hermes-observability-guide.md)（仅史料，入口命令已失效）；退役详情与 PR 跟进见 `~/Downloads/hermes-pr-115989-handoff.md`。

**新观测路径（2026-10-16 起）**：gateway health export 走 OTLP 导出到 fagi（`http://127.0.0.1:4318/v1/traces`，fagi Tracing 页按项目 `hermes-gateway` 看 span；spans-only，metrics/logs 桥已关）。排查导出问题（401/404/400 定层、配置位置、凭据格式）→ 看记忆 `hermes-fagi-otlp-health-export`；框架补丁（logs_bridge_enabled 开关 + project_name 白名单）= hermes-agent carried commit `2b49344711`，上游 PR 候选。

## 生产零写入判据的写入归属（s4 4.P1 / t1-04 4.1）

改「套件对生产 contrib-data 零写入」判据，或看到 s4 4.P1 / t1-04 4.1 因生产写手（approval-collect / notify 等）在窗口内落笔而红时，**先读 [`scripts/contrib/tests/README.md`](scripts/contrib/tests/README.md) 的「写入归属引擎」节** —— 引擎 `scripts/contrib/tests/lib/write-attribution.sh` + 清单 `scripts/contrib/tests/lib/production-writers.tsv`（三值类别 suite/external/outside-surface、字母表与佐证近邻规则、**删除类归属 `corroborated-delete`（父目录 mtime 锚 + 富快照侧车 `<out>.dirs`）**、近邻不成立时追加的**跨窗所有权链 D-α**（窗口前字节区有含被删物 stem 的具名记录 ∧ 写手本窗活跃 ⇒ `ownership-delete-ok`；`WA_OWNER_MIN_STEM=8`）、六个注入旋钮 `S4_P1_INJECT`（含删除类两段式 `canary-delete` / `external-delete`）、覆盖守卫与残余风险）；生产侧复跑配方见该节末指针。

## Hermes Agent 环境

- **版本**: main 直营（2026-09-19 快进 origin/main@e818827191+ + cherry-pick `f4e067a233` kanban.auto_subscribe_mode = 上游 PR #115989；observability-stack 分支已退役，见记忆 [[hermes-upgrade-mechanism]]）
- **安装路径**: `/Users/stringzhao/workspace/hermes-agent/`
- **CLI 路径**: `/Users/stringzhao/.local/bin/hermes`
- **用户数据目录**: `~/.hermes/`（config.yaml、sessions、skills、memories、cron、logs 等）
- **当前模型**: `glm-5.3-flash`（glm-flash-echo 套餐，BigModel anthropic 端点 `https://open.bigmodel.cn/api/anthropic`，key 在 `~/.hermes/.env` 的 `GLM_FLASH_ECHO_API_KEY`；2026-11-08 用 `gcli hermes "glm flash echo"` 从 lastest 切到 echo（第十二次切换；近三次轨迹 10-30 lastest → 11-02 echo → 11-03 lastest → 11-08 echo）——**fallback 链已定形为异池对冲标准：primary=echo 时 fallback=glm-flash/lastest（BIGMODEL key 池），11-08 用户拍板落地；以后两池互切时 fallback 始终指向另一池，勿再退化为同指**。切换安全时序（11-08 定形）：gcli 重启网关会掐死飞行中的 operator 班次触发 fail-safe 永久暂停——**先 `hermes cron pause 3e5c6e23e260` → gcli 切换 → 补 pin → `hermes cron resume`**；gcli 跳过 paused job 的 pin，切后必须全量扫 `~/.hermes/cron/jobs.json`（pin 在 job 顶层 `provider`/`model` 字段，`provider_snapshot` 多为 null/字符串勿依赖）连 paused 一起用 `hermes cron edit` 补；config 备份 `~/.hermes/config.yaml.bak-before-glm-flash-echo-1794146111`；⚠CC shell 里调 gcli/hermes 须 `env -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_API_KEY -u ANTHROPIC_BASE_URL`；state.db 里 custom provider 的 `billing_provider` 统一记 `custom`，真锚=`billing_base_url`，切换验证时别把 `custom` 当失败；ping 超时≠池死，先 curl 端点定谳）
- **终端后端**: local（命令直接在宿主机执行）
- **当前工具集**: hermes-cli

## 常用命令速查

### 手机验证码拉取（smsctl）

**需要拿 Pura X Max 上的短信验证码时**（登录/绑定/授权场景自助获取，不再找用户人工转发）：全局命令 `smsctl code` 提取验证码（`--from 关键词` 按发送者过滤）、`smsctl list [N]` 看最近会话（`hd sms` 等价，任意目录可跑）。前提=hdc 在线 + 手机亮屏已解锁（锁屏拉不到，鸿蒙禁止自动解锁）。能力 SSOT 已迁 honeydo 仓 `packages/sms/`（用法与硬边界见其 USAGE.md）；本仓 `scripts/sms/smsctl.sh` 为原型存档，不再维护。

### 交互式聊天

```bash
hermes                    # 进入交互式 CLI 聊天
hermes chat               # 同上
hermes --tui              # TUI 模式（Node/React 前端）
hermes -z "描述你的需求"    # 单次非交互式任务
hermes -m "模型名"         # 指定模型
hermes -t "工具集名"       # 指定工具集
hermes --resume SESSION   # 恢复指定会话
hermes --continue         # 继续最近会话
hermes --accept-hooks     # 自动批准高危操作（慎用）
hermes --yolo             # 跳过所有确认（慎用）
```

### 配置管理

```bash
hermes config             # 查看完整配置
hermes config get <key>   # 读取指定配置项
hermes config set <key> <value>  # 修改配置项
hermes model              # 切换默认模型/提供商
hermes tools              # 配置启用的工具
hermes setup              # 重新运行设置向导
```

### 会话管理

```bash
hermes sessions list      # 列出历史会话
hermes sessions browse    # 交互式会话浏览器（支持 FTS5 搜索）
hermes sessions export <id>  # 导出会话
hermes sessions delete <id>   # 删除会话
hermes logs               # 浏览日志
```

### 网关（多平台消息）

```bash
hermes gateway            # 前台运行消息网关
hermes gateway start      # 后台启动网关服务
hermes gateway stop       # 停止网关
hermes gateway status     # 网关状态
hermes gateway install    # 安装为系统服务（launchd）
```

### Cron 定时任务

```bash
hermes cron               # 进入 cron 管理交互界面
hermes cron list          # 列出所有 cron 任务
hermes cron status        # 查看定时任务状态
```

### 高级功能

```bash
hermes acp                # 以 ACP 服务器模式运行（供 VS Code/Zed/JetBrains 集成）
hermes mcp serve          # 以 MCP 服务器模式运行（供 Claude Desktop 等客户端调用）
hermes dashboard          # 启动 Web 仪表盘
hermes doctor             # 诊断配置和依赖
hermes skills             # 搜索、安装、管理技能
hermes plugins            # 管理插件
hermes profile            # 多实例配置管理
hermes update             # 更新到最新版本
hermes version            # 显示版本
```

### 终端后端切换

```bash
hermes config set terminal.backend local      # 本地执行（默认）
hermes config set terminal.backend docker     # Docker 容器隔离执行
hermes config set terminal.backend ssh        # SSH 远程执行
hermes config set terminal.backend modal      # Modal 云执行
# 需要相应的环境变量和配置
```

## 架构概览

```
用户输入 → hermes CLI (cli.py / hermes_cli/main.py)
         → AIAgent (run_agent.py) → 会话循环
              ├── prompt_builder.py → 组装 system prompt
              ├── model_tools.py → 工具发现/调用
              │    ├── tools/registry.py → 工具注册中心
              │    └── tools/*.py → 40+ 内置工具
              ├── tools/environments/ → 终端后端 (local/docker/ssh/modal)
              ├── agent/memory_manager.py → 记忆管理
              ├── agent/context_compressor.py → 上下文压缩
              └── agent/skill_commands.py → 技能系统
         → hermes_state.py → SQLite + FTS5 持久化会话
```

## 关键文件位置

| 文件 | 说明 |
|------|------|
| `~/.hermes/config.yaml` | 主配置文件 |
| `~/.hermes/.env` | API 密钥等敏感信息 |
| `~/.hermes/sessions/` | SQLite 会话存储（含 FTS5 全文索引） |
| `~/.hermes/skills/` | 技能目录 |
| `~/.hermes/memories/` | 记忆存储 |
| `~/.hermes/cron/` | Cron 任务定义 |
| `~/.hermes/logs/` | 日志文件 |
| `~/.hermes/SOUL.md` | Agent 人格/自定义指令 |
| `~/.hermes/skins/` | 皮肤/主题（YAML） |

## Claude Code 操作模式

当前目录下，Claude Code 可以：

1. **执行 hermes 命令**：直接通过 Bash 工具运行 `hermes` 相关命令
2. **管理配置**：读写 `~/.hermes/config.yaml` 和 `~/.hermes/.env`
3. **查看状态**：`hermes status`、`hermes doctor`、`hermes logs`
4. **操作会话**：`hermes sessions list/browse/export`
5. **管理 cron 任务**：`hermes cron list/status`
6. **管理网关**：`hermes gateway start/stop/status`
7. **更新 agent**：`hermes update`

### 常用操作示例

```bash
# 快速任务：让 hermes 完成一次性工作
hermes -z "帮我检查当前目录的 git 状态并汇报"

# 指定模型执行
hermes -m "anthropic/claude-opus-4-6" -z "复杂的代码审查任务"

# 恢复之前的会话继续工作
hermes --resume <session_id>

# 查看最近的会话
hermes sessions list | head -20

# 诊断问题
hermes doctor
```

## whisper 语音转写

本机已部署高性能 whisper 语音识别环境，利用 M4 Max 的 Metal GPU / ANE 加速。

### 基本用法

```bash
# 激活虚拟环境
source /Users/stringzhao/workspace/martin/.venv/bin/activate

# 基本转写（默认 mlx 引擎 + tiny 模型 + 中文 + txt 输出）
python scripts/transcribe.py audio.m4a

# 高精度转写（large-v3 模型，推荐用于重要内容）
python scripts/transcribe.py audio.m4a --model large-v3

# 速度优先（large-v3-turbo，精度接近 large-v3 但更快）
python scripts/transcribe.py audio.m4a --model large-v3-turbo
```

### 参数速查

| 参数 | 可选值 | 默认值 | 说明 |
|------|--------|--------|------|
| `audio` | 文件路径 | - | 输入音频（支持 wav/m4a/mp3 等） |
| `--engine` | mlx / faster / whisper | mlx | 推理引擎 |
| `--model` | tiny / base / small / medium / large-v3 / large-v3-turbo | tiny | 模型尺寸 |
| `--language` | zh / en / auto | zh | 语言 |
| `--output-format` | txt / srt / vtt / json | txt | 输出格式 |
| `--output-dir` | 目录路径 | . | 输出目录 |

### 模型选择

| 场景 | 模型 | 大小 | 速度 |
|------|------|------|------|
| 快速测试 | tiny | ~75MB | 极快 |
| 日常转写 | base | ~150MB | 快 |
| 高精度 | large-v3 | ~3GB | 中速 |
| 高精度快速 | large-v3-turbo | ~1.5GB | 较快 |

### 输出格式示例

```bash
# SRT 字幕
python scripts/transcribe.py audio.m4a --output-format srt

# JSON（含时间戳，适合程序处理）
python scripts/transcribe.py audio.m4a --output-format json

# 英语转写
python scripts/transcribe.py audio.m4a --language en
```

### 环境说明

- Python 3.12 虚拟环境位于 `.venv/`（brew 强制要求 PEP 668）
- 模型缓存：`~/.cache/huggingface/`
- 引擎优先级：mlx-whisper（Metal GPU 加速）> faster-whisper（备选）> openai-whisper（兼容层）

## 真机验证码自动通过（captcha-ab）

点评等真机自动化遇到验证码、要让 AI 自己过码时，**先读 [`scripts/captcha-ab/REPORT.md`](scripts/captcha-ab/REPORT.md)**——真机 A/B 实测结论：分型路由（滑块→本地 CV 白描边检测 13ms/1px；图形文字与点选→VLM 且定位必须用 bbox_2d 0-1000 原生 grounding 格式，绝对像素坐标有系统性偏移；ddddocr 经典模型对现代彩字验证码失效但 det 检测框可用）；含可复跑 harness（鸿蒙原生出题 app `harmony-space/apps/captchaab/` + 种子镜像 oracle + `scripts/captcha-ab/ab_eval.py` 五子命令）。已知上限：鸿蒙 swipe 只有人手直线（轨迹仿真无通道）。

## Soma 精力教练（Apple Watch → 本机 receiver → hermes 教练，2026-11-16 立项；2026-11-24 改自动班次；2026-12-08 由「恢复教练」改为精力教练；2026-12-13 扩到「精力 + 长期健康」）

- **改教练行为**（能力边界、说话口径、给它的材料）→ 改 `skills/recovery-coach/SKILL.md`（真源，一页），部署副本在 `~/.hermes/skills/domain/recovery-coach/`——改完 `cp -R` 过去再用 `/usr/bin/diff -r` 自证。AI First：skill 只交代「他是谁、成绩单、材料在哪、数据在哪、你能做什么」，不写规则清单。
- **description 不超过 60 字符、触发词在前**：hermes 技能索引只显示前 60 字符（`agent/skill_utils.py` 的 `SKILL_PROMPT_DESC_LIMIT`），写在后面的触发词模型看不到（2026-12-13 查出的「该触发没触发」根因）。班次的最终回复会原样进微信（job 不包壳），所以 SKILL 里交代了「最终回复就是你对他说的话」。
- **改关于他的事实**（目标、痛点、约束、喜好）→ 只改 `~/workspace/recovery-coach/PROFILE.md`（他的原话，教练在对话中维护）。领域证据在 skill 的三份地图里，都当阅读材料、每条要有能核对的出处：`references/energy-science.md`（精力与晚间没电）、`references/training-science.md`（训练进阶、力量、教动作、恢复分级、疼痛分诊）、`references/health-scorecard.md`（长期健康记分卡、体检怎么读、一次性筛查）。
- **形态**：1 个 hermes cron「精力教练班次」（每日 10:07 / 21:07）+ 1 skill + 数据目录 `~/workspace/recovery-coach/`。判断全部由 LLM 做；不想打扰时回复 `[SILENT]`（本文件「hermes 外发消息规范」同款纪律），来问精力分是约定的每日动作。
- **成绩单**：每天的成绩单 = 分时段精力分（早 / 白 / 晚，各 1–5），记在 `~/workspace/recovery-coach/ledger/<日期>.json`（`date` / `energy{morning,day,evening}` / `note`）；慢成绩单 = 隔 6–12 周复测的硬指标，他的体检、体测、血压记在 `health-record.md`；练完口述的一句记在 `training-log.md`。2026-11 的单日总分文件是历史。
- **数据**：真源 = receiver SQLite。看全貌先跑 `scripts/weekly_view.py`（睡眠、训练强度与跑后心率回落、步数、静息心率、精力分，有新指标时附补充线索；自测 `scripts/test_weekly_view.py`）；细查经 MCP 服务器 `health-bridge` 只读直查（取数速查、SQLite 直查、锻炼类型码、新增 7 项指标口径见 `references/data-tools.md`）。数据晚到是常态，看到缺口先看周视图表头的数据截止时间。教动作时用 `scripts/exercise_demo.py`（wger 开放动作库，CC-BY-SA，自测 `scripts/test_exercise_demo.py`）拉取短视频/图示，经微信 `MEDIA:/绝对路径` 原生发送；微信语音走 hermes 本地中文 STT（`~/.hermes/config.yaml` `stt.provider: local_zh` → `~/.hermes/scripts/local_stt_zh.py` + 本机缓存 faster-whisper-small），口述训练与体测数字须先回显确认再入账。`coach-memory.md` 是教练跨次记忆；判读产物经 `POST /v1/insights` 落到 `insights/latest.json` 给 Soma App 回显（格式见 `references/insights-format.md`）。同步排障不归教练（另有 freshness 监控）。旧 PLAN.md / REPORT-FRAMEWORK.md / 旧记忆归档在 `~/workspace/recovery-coach/archive/20261208-pre-energy/`。
- **动发送端 / 接收端**（RN 发送端、HealthKit、batch.v1 协议、部署监控）→ 看 harmony-space `services/soma-receiver/README.md`（vendor 来源/剪枝/部署真源）与其 `deploy/README.md`（新鲜度监控 + .local 寻址）。

## 色彩体系（stringzhao-life）

本项目 UI / 状态栏统一采用「苔绿 Sage」色彩体系（来源 [stringzhao.life/colors](https://stringzhao.life/colors)）。完整设计资产沉淀在 [`statusline-sage/COLORS.md`](statusline-sage/COLORS.md)：品牌色、核心色板、辅助色板、色彩关系、CSS Tokens、交互原则。

核心语义色：
- 苔 **Sage** `#3A7D68` — 品牌主色、clean git `⎇`、低用量指标（<60%）
- 苔浅 **Sage Light** `#52A688` — 路径 / 分支名 / 项目名（活跃态）
- 琥 **Amber** `#D4920A` — warning / 中用量（60–85%）/ worktree 标记
- 朱 **Vermillion** `#D94F3D` — destructive / 高用量（≥85%）/ dirty 计数 / **高峰期倍率警示**
- 天 **Sky** `#3B87CC` — info / 模型名
- 烟 **Smoke** `#8F8F8D` — 分隔符 `│`、辅助标签

设计原则：纸/墨铺底、苔绿点睛；三级灰阶（雾/烟/炭）承接信息层级；琥/朱/天对应 warning / destructive / info 语义状态。**朱红仅用于"高代价/警示"语义**——高峰期 token 3 倍消耗即归此列。新增 UI 一律按此取色；换配色改 `statusline-sage.sh` 顶部色彩函数的 RGB 三元组（truecolor 24-bit 实现）。

## 注意事项

- Hermes Agent 主模型走自定义 provider（`providers.glm-flash`，`transport: anthropic_messages`）；换 provider 后记得 pin 带 provider/model 快照的 cron 任务，否则 drift_skip 会 fail closed
- 配置文件 `~/.hermes/config.yaml` 格式为 YAML，修改后 `hermes` 会自动加载
- API 密钥等敏感信息存放在 `~/.hermes/.env`，不要提交到版本控制
- 会话数据（SQLite）在 `~/.hermes/sessions/`，支持 FTS5 全文搜索
- 网关支持 Telegram、Discord、Slack、微信、飞书等 15+ 平台
- `--accept-hooks` 和 `--yolo` 会跳过安全确认，仅在信任的环境下使用
