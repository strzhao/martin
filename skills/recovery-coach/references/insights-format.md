# 判读产物（soma.insights.v1）

Soma App 判读屏显示的 JSON。规范真源：harmony-space `services/soma-receiver/docs/insights-v1.md`。

## 必需字段

| 字段 | 写什么 |
|---|---|
| `schema` | 恒为 `"soma.insights.v1"` |
| `generated_at` | 判读时刻，带时区的 ISO 时间，如 `2026-12-08T21:10:00+08:00` |
| `status` | `green` / `yellow` / `red` |
| `headline` | 给他看的一句话结论，App 首屏主显 |

## 可选字段

| 字段 | 写什么 |
|---|---|
| `alerts` | 需要他动手的事：`[{id?, title, action?}]`，没有就 `[]` |
| `dimensions` | 详情页展开的六行，key 固定为 `sleep` / `recovery` / `illness` / `activity` / `subjective` / `experiment`，label 和 note 你自己写（比如把 subjective 当「精力分」、experiment 当「在试的事」）；每条 `{key, label, verdict, note}` |
| `data_coverage` | `{days_present, days_expected, missing: [日期]}`，精力分缺的天如实填 |
| `period`、`next_variable` | 判读周期 `{label, start, end}`；下一步想试的事 |

## 样例

```json
{
  "schema": "soma.insights.v1",
  "generated_at": "2026-12-08T21:10:00+08:00",
  "status": "green",
  "headline": "🟢 昨晚 0:50 睡、7 点起，今天早上练了 25 分钟。晚上精力等你打分。",
  "alerts": [],
  "dimensions": [
    {"key": "sleep", "label": "睡眠", "verdict": "green", "note": "7h19m，深睡偏少"},
    {"key": "recovery", "label": "恢复", "verdict": "green", "note": "静息心率 61，平稳"},
    {"key": "illness", "label": "身体预警", "verdict": "green", "note": "无异常"},
    {"key": "activity", "label": "活动", "verdict": "green", "note": "今早跑步机 25 分钟"},
    {"key": "subjective", "label": "精力分", "verdict": "yellow", "note": "今晚的分还没打"},
    {"key": "experiment", "label": "在试的事", "verdict": "green", "note": "固定起床时间，第 3 天"}
  ],
  "data_coverage": {"days_present": 1, "days_expected": 7, "missing": ["2026-12-02", "2026-12-03"]}
}
```

## 提交

把 JSON 写到 `~/workspace/recovery-coach/insights/draft.json`，再运行：

```bash
python3 ~/.hermes/skills/domain/recovery-coach/scripts/publish_insights.py
```

脚本先本地校验再 POST 给 receiver。App 超过两天没收到新产物会标「陈旧」，所以每次班次都写一份，哪怕一切正常。

失败时看退出码：

- 报 422：按返回的字段提示改 draft，重跑。
- 报缺凭证或 401 / 403：不要自己签发或写入凭证，跳过这次产物，在班次回复里说一句，等他处理。
- 连不上 receiver 或其他失败：这次放弃，下次班次再写，不重试。
