# 取数速查（health-bridge MCP）

## 连接

- MCP 服务器名 `health-bridge`。工具全名是 `mcp__health_bridge__<工具名>`，例如 `mcp__health_bridge__get_sleep_report`。下文省略前缀。
- 全部只读。数据 = 本机 receiver 的 SQLite 真源。用户时区 `Asia/Shanghai`。

## 先看有什么

- `get_bridge_status`：库内计数、最近同步时间。怀疑数据断流先看这里。
- `list_synced_metrics`：每个指标现有多少条、起止时间。没有的指标就是没采到，别硬算。

## 睡眠（按本地日界，优先用）

- `get_sleep_report`：某个「醒来日」的全部睡眠段，含碎片睡眠和小睡。早班看昨夜：`timezone: "Asia/Shanghai"`，`local_date` 传**今天**（醒来那天就是今天），或直接省略（默认 = 查询时刻的本地今天）；`include_intervals: false`。
- `get_latest_sleep_period`：某个时刻之前最近的一段睡眠。参数 `timezone` + `reference_time`（UTC 时刻）。
- **清晨取数空结果的兜底**：早晨他已醒、手机还没把夜间段同步成「今晨结束」时，`get_sleep_report(local_date=今天)` 返回 `no_eligible_periods`——这是进行中的会话被排除，不是断流，别就此说「没数据」。改调 `get_latest_sleep_period`（`reference_time` = 当前 UTC 时刻），捞最近一段已完成的过夜睡眠；核对其 `local_start/local_end` 覆盖昨晚到今晨，就当昨夜数据用。

## 恢复与活动指标

- 稀疏指标（`resting_heart_rate`、`heart_rate_variability_sdnn`、`skin_temperature`、`respiratory_rate`）用 `get_timeseries`：参数 `type_codes`（数组）+ `start_time` / `end_time`（UTC，`YYYY-MM-DDTHH:MM:SSZ`，左闭右开）。单次最多 500 点，超出会标 `truncated`；这类指标量小，7 天够用。
- 已经过完的天的合计用 `get_daily_summary`（参数 `start_date` / `end_date`，`YYYY-MM-DD`，左闭右开）。样本特别密的指标（如 `energy`）在 `get_timeseries` 里会被 500 点截断，只能靠它。
- 锻炼用 `get_workouts`：`start_date` / `end_date`，左闭右开。
- 晚班要看**今天**的负荷：今天还没过完，日汇总里没有今天。改用 `get_timeseries` 取今天这段（`exercise_time`、`steps` 量小，够用），锻炼看 `get_workouts`。

## 锻炼类型码

`workouts.workout_type` 是 Apple `HKWorkoutActivityType` 的十进制码（iOS SDK 头文件核对过）：37 跑步 · 52 步行 · 13 骑行 · 46 游泳 · 50 传统力量（器械、自由重量）· 20 功能性力量（哑铃、自重）· 16 椭圆机 · 35 划船机 · 11 综合训练 · 63 HIIT · 57 瑜伽 · 62 柔韧 · 59 核心 · 24 徒步 · 3000 其他。手表常把跑步机快走、慢跑混记成步行或跑步，类型码只当线索，他练了什么以他说的为准。

## 日界陷阱

- 按天的三个工具（`get_daily_summary`、`get_workouts`、`get_sleep_summary`）切的是 **UTC 日**，不是本地日：`start_date="2026-11-23"`、`end_date="2026-11-24"` 查的是 UTC 的 11-23。起止同一天返回空。
- 本地一天（11-23 00:00 ~ 24:00，+08:00）对应 UTC `11-22T16:00Z ~ 11-23T16:00Z`，横跨两个 UTC 日。要某个**本地日**的量，别用按天的工具，用 `get_timeseries` 取 `start_time=<本地日 00:00 对应的 UTC>`、`end_time=<次日 00:00 对应的 UTC>`，自己加总。超过 500 点加不了的指标，就用按天工具的结果，并在结论里注明这是 UTC 日界的近似。
- 时间参数只认 UTC 的 `Z` 结尾格式，不接受带偏移的本地时间。

## 指标码

采集端会增减指标，以 `list_synced_metrics` 的实时结果为准。睡眠是会话不是样本，不在 `get_timeseries` 里。

新增体能与环境指标（2026-12 起接入 Soma App，首次同步需在手机端确认授权）：

| 指标码 | 单位 | 用法与口径注意 |
|---|---|---|
| `vo2_max` | `mL/kg/min` | 心肺适能估算，**只看月级趋势**；Apple Watch 绝对值系统性低估约 5–6，别拿单次绝对值给水平贴标签 |
| `walking_heart_rate_average` | `count/min` | 步行平均心率，被动有氧效率线索，看同人周/月趋势 |
| `heart_rate_recovery_one_minute` | `count/min` | 手表原生记录的运动后 1 分钟心率回落，周视图优先用它 |
| `time_in_daylight` | `minutes` | 户外日照时长（日求和），服务夜猫子节律锚定与晨跑场景 |
| `sleeping_breathing_disturbances` | `count` | 夜间呼吸扰动（iOS 18+），周级趋势用于排查「睡够仍犯困」 |
| `headphone_audio_exposure` | `dBASPL` | 耳机音量暴露，周检项（持续 ≥80 dBA 提醒护耳） |
| `environmental_audio_exposure` | `dBASPL` | 环境噪音暴露 |

## 直查 receiver SQLite（MCP 工具覆盖不到时）

MCP 工具答不了的细粒度问题（各 stage 分段时长、断流窗口样本核对、sync 历史班次）直接读库：

```bash
sqlite3 "/Users/stringzhao/Library/Application Support/SomaReceiver/health.sqlite" "..."
```

- **先 `PRAGMA table_info(<表>)` 再写查询**——列名是 snake_case 且与 HealthKit 术语不同（样本时间列是 `start_time`/`end_time`，存 UTC ISO 文本；不是 startDate/epoch 毫秒），凭直觉写列名必撞 parse error。
- 关键表：`samples`（type_code/start_time/end_time/value）；`sleep_sessions` + `sleep_stage_intervals`（按 `sleep_session_id` join，stage∈core/deep/rem/awake，时长 = `(julianday(end_time)-julianday(start_time))*1440` 分钟）；`workouts`；`sync_runs`（断流排查看最后 succeeded 行的时间与批大小）。
- 分段质量判定要近 5-7 晚同窗口对照：deep 集中在入睡后 1-2 小时，晚睡夜的首段可能落在数据窗口边界外——单夜异常低先对照再定调，勿直接报警。
