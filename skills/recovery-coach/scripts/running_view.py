#!/usr/bin/env python3
"""把最近几周的跑步记录与周跑量骨架、有氧漂移/效率、同期精力分排成两张表（跑步视图）。

用法（任意目录）：

    python3 running_view.py [--weeks 6] [--until 2026-12-14]

读三处，全部只读：

- receiver 的 SQLite：跑步锻炼（workout_type=37）、心率序列、跑后 1 分钟心率恢复、VO2max、步行心率、静息心率
- ~/workspace/recovery-coach/ledger/<日期>.json：每周平均精力分（早/白/晚）
- ~/workspace/recovery-coach/training-log.md：训练笔录（含未戴表/自述跑步）

日界与自然周（周一~周日）一律按本地时间（Asia/Shanghai）。缺的数据显示为「—」，不补、不猜。
只用 Python 标准库。数据库路径可用环境变量 SOMA_HEALTH_DB 覆盖。
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

LOCAL_TZ = timezone(timedelta(hours=8))  # Asia/Shanghai，没有夏令时
DEFAULT_DB = Path("~/Library/Application Support/SomaReceiver/health.sqlite")
DEFAULT_LEDGER = Path("~/workspace/recovery-coach/ledger")
DEFAULT_LOG = Path("~/workspace/recovery-coach/training-log.md")

RUN_WORKOUT_TYPE = 37
WARMUP_SKIP_SECONDS = 180   # 算稳态心率漂移时跳过前 3 分钟（总时长 >= 10 分钟才跳过）
MIN_STEADY_DURATION = 600   # 10 分钟以上才跳过前 3 分钟热身
HRR_OFFSET_SECONDS = 60
HRR_TOLERANCE_SECONDS = 20
STALE_AFTER_HOURS = 24
LOG_TAIL_LINES = 8
MISSING = "—"


def parse_utc(text: str) -> datetime:
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def to_utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def open_db(path: Path) -> sqlite3.Connection | None:
    expanded = path.expanduser()
    if not expanded.is_file():
        return None
    try:
        return sqlite3.connect(f"file:{expanded}?mode=ro", uri=True)
    except sqlite3.Error:
        return None


def latest_sample_time(conn: sqlite3.Connection) -> datetime | None:
    try:
        row = conn.execute("SELECT MAX(end_time) FROM samples").fetchone()
    except sqlite3.Error:
        return None
    return parse_utc(row[0]) if row and row[0] else None


def relative_day(moment: datetime, now: datetime) -> str:
    days = (now.astimezone(LOCAL_TZ).date() - moment.astimezone(LOCAL_TZ).date()).days
    if days <= 0:
        return "今天"
    return {1: "昨天", 2: "前天"}.get(days, f"{days} 天前")


def format_pace(duration_seconds: float, distance_meters: float | None) -> str:
    if not distance_meters or distance_meters <= 0 or duration_seconds <= 0:
        return MISSING
    sec_per_km = duration_seconds / (distance_meters / 1000.0)
    minutes, seconds = divmod(round(sec_per_km), 60)
    return f"{minutes}′{seconds:02d}″"


def native_workout_hrr(conn: sqlite3.Connection, end: str) -> int | None:
    end_moment = parse_utc(end)
    lo = to_utc_text(end_moment - timedelta(seconds=60))
    hi = to_utc_text(end_moment + timedelta(seconds=300))
    try:
        row = conn.execute(
            "SELECT value FROM samples WHERE type_code = 'heart_rate_recovery_one_minute' "
            "AND start_time >= ? AND start_time <= ? ORDER BY start_time LIMIT 1",
            (lo, hi),
        ).fetchone()
    except sqlite3.Error:
        return None
    return round(float(row[0])) if row and row[0] is not None else None


def run_heart_metrics(conn: sqlite3.Connection, start: str, end: str) -> dict:
    """计算单次跑步的均/高心率、前半→后半稳态心率漂移，以及跑后 60 秒回落。"""
    t0 = parse_utc(start)
    t1 = parse_utc(end)
    try:
        rows = conn.execute(
            "SELECT start_time, value FROM samples WHERE type_code = 'heart_rate' "
            "AND start_time >= ? AND start_time <= ? ORDER BY start_time",
            (start, to_utc_text(t1 + timedelta(seconds=HRR_OFFSET_SECONDS + HRR_TOLERANCE_SECONDS))),
        ).fetchall()
    except sqlite3.Error:
        rows = []

    parsed = [(parse_utc(ts), float(v)) for ts, v in rows if v is not None]
    inside = [(t, v) for t, v in parsed if t <= t1]
    native_hrr = native_workout_hrr(conn, end)
    if not inside:
        return {"avg": None, "max": None, "h1": None, "h2": None, "drift": None, "hrr": native_hrr}

    values = [v for _, v in inside]
    avg_hr = sum(values) / len(values)
    max_hr = max(values)

    # 稳态前半→后半心率：10 分钟以上跳过前 3 分钟起跑爬坡；若跳过后样本不够则退回全段对半
    wall_seconds = (t1 - t0).total_seconds()
    window_start = t0 + timedelta(seconds=WARMUP_SKIP_SECONDS) if wall_seconds >= MIN_STEADY_DURATION else t0
    steady = [(t, v) for t, v in inside if t >= window_start]
    if len(steady) < 2:
        steady = inside
        window_start = t0
    mid = window_start + (t1 - window_start) / 2
    first_half = [v for t, v in steady if t < mid]
    second_half = [v for t, v in steady if t >= mid]
    if first_half and second_half:
        h1 = round(sum(first_half) / len(first_half))
        h2 = round(sum(second_half) / len(second_half))
        drift = h2 - h1
    else:
        h1 = h2 = drift = None

    hrr = native_hrr
    if hrr is None:
        target = t1 + timedelta(seconds=HRR_OFFSET_SECONDS)
        later = [(t, v) for t, v in parsed if abs((t - target).total_seconds()) <= HRR_TOLERANCE_SECONDS]
        if later:
            nearest = min(later, key=lambda item: abs((item[0] - target).total_seconds()))
            hrr = round(inside[-1][1] - nearest[1])

    return {"avg": avg_hr, "max": round(max_hr), "h1": h1, "h2": h2, "drift": drift, "hrr": hrr}


def fetch_runs(conn: sqlite3.Connection, range_start: str, range_end: str) -> list[dict]:
    """读取时间窗内的跑步锻炼（workout_type = 37），兼容缺列的最小测试库。"""
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(workouts)").fetchall()}
    except sqlite3.Error:
        return []
    select_dur = "duration_seconds" if "duration_seconds" in cols else "NULL"
    select_dist = "distance_meters" if "distance_meters" in cols else "NULL"
    try:
        rows = conn.execute(
            f"SELECT workout_type, start_time, end_time, {select_dur}, {select_dist} "
            "FROM workouts WHERE start_time >= ? AND start_time < ? ORDER BY start_time",
            (range_start, range_end),
        ).fetchall()
    except sqlite3.Error:
        return []

    runs: list[dict] = []
    for wt, start_text, end_text, dur_sec, dist_m in rows:
        try:
            if int(wt) != RUN_WORKOUT_TYPE:
                continue
        except (TypeError, ValueError):
            continue
        t0 = parse_utc(start_text)
        t1 = parse_utc(end_text)
        duration = float(dur_sec) if dur_sec is not None and float(dur_sec) > 0 else max((t1 - t0).total_seconds(), 0.0)
        distance = float(dist_m) if dist_m is not None and float(dist_m) > 0 else None
        runs.append(
            {
                "start_text": start_text,
                "end_text": end_text,
                "start_local": t0.astimezone(LOCAL_TZ),
                "day": t0.astimezone(LOCAL_TZ).date(),
                "duration_seconds": duration,
                "distance_meters": distance,
            }
        )
    return runs


def max_consecutive_days(days: set[date]) -> int:
    if not days:
        return 0
    ordered = sorted(days)
    best = cur = 1
    for prev, curr in zip(ordered, ordered[1:]):
        if (curr - prev).days == 1:
            cur += 1
            best = max(best, cur)
        else:
            cur = 1
    return best


def week_monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def load_week_energy(ledger_dir: Path, monday: date, sunday: date) -> str:
    root = ledger_dir.expanduser()
    if not root.is_dir():
        return "/".join([MISSING] * 3)
    buckets: dict[str, list[float]] = {"morning": [], "day": [], "evening": []}
    for offset in range(7):
        day = monday + timedelta(days=offset)
        if day > sunday:
            break
        path = root / f"{day.isoformat()}.json"
        if not path.is_file():
            continue
        try:
            energy = json.loads(path.read_text(encoding="utf-8")).get("energy")
        except (OSError, ValueError):
            continue
        if isinstance(energy, dict):
            for key in ("morning", "day", "evening"):
                val = energy.get(key)
                if isinstance(val, (int, float)):
                    buckets[key].append(float(val))
    parts = [
        f"{sum(buckets[k]) / len(buckets[k]):.1f}" if buckets[k] else MISSING
        for k in ("morning", "day", "evening")
    ]
    return "/".join(parts)


def running_clues(conn: sqlite3.Connection, until: date) -> list[str]:
    clues: list[str] = []
    end_utc = to_utc_text(datetime.combine(until + timedelta(days=1), datetime.min.time(), tzinfo=LOCAL_TZ))
    start_14d = to_utc_text(datetime.combine(until - timedelta(days=13), datetime.min.time(), tzinfo=LOCAL_TZ))
    start_30d = to_utc_text(datetime.combine(until - timedelta(days=29), datetime.min.time(), tzinfo=LOCAL_TZ))

    try:
        vo2_rows = conn.execute(
            "SELECT start_time, value FROM samples WHERE type_code = 'vo2_max' "
            "AND start_time < ? ORDER BY start_time DESC LIMIT 30",
            (end_utc,),
        ).fetchall()
    except sqlite3.Error:
        vo2_rows = []
    if vo2_rows:
        latest_ts, latest_val = parse_utc(vo2_rows[0][0]), float(vo2_rows[0][1])
        older = [float(v) for ts, v in vo2_rows[1:] if ts <= start_30d]
        delta = f"（较 30 天前 {latest_val - older[0]:+.1f}）" if older else ""
        clues.append(
            f"VO2max 最新 {latest_val:.1f} mL/kg/min（{latest_ts.astimezone(LOCAL_TZ).strftime('%m-%d')}）{delta}——手表绝对值偏低约 5–6，只看月趋势"
        )

    for code, label in (
        ("resting_heart_rate", "静息心率（近 14 天均值）"),
        ("walking_heart_rate_average", "步行平均心率（近 14 天均值）"),
    ):
        try:
            vals = [
                float(r[0])
                for r in conn.execute(
                    "SELECT value FROM samples WHERE type_code = ? AND start_time >= ? AND start_time < ?",
                    (code, start_14d, end_utc),
                ).fetchall()
                if r[0] is not None
            ]
        except sqlite3.Error:
            vals = []
        if vals:
            clues.append(f"{label}：{round(sum(vals) / len(vals))} bpm（{len(vals)} 条）")

    return clues


def render(
    weeks: int,
    until: date,
    db_path: Path,
    ledger_dir: Path,
    log_path: Path,
    now: datetime | None = None,
) -> str:
    now = now or datetime.now(LOCAL_TZ)
    current_monday = week_monday(until)
    first_monday = current_monday - timedelta(weeks=weeks - 1)
    conn = open_db(db_path)
    notes: list[str] = []
    runs: list[dict] = []

    if conn is None:
        notes.append(f"健康库读不到（{db_path.expanduser()}），手表跑步记录为空。")
    else:
        latest = latest_sample_time(conn)
        if latest is None:
            notes.append("健康库里还没有任何样本。")
        else:
            age_hours = (now - latest.astimezone(LOCAL_TZ)).total_seconds() / 3600
            freshness = f"数据截至 {latest.astimezone(LOCAL_TZ).strftime('%m-%d %H:%M')}（{relative_day(latest, now)}）"
            if age_hours > STALE_AFTER_HOURS:
                freshness += f"，已经 {age_hours / 24:.1f} 天没更新——数据晚到是常态，不代表他没戴表"
            notes.append(freshness)
        range_start = to_utc_text(datetime.combine(first_monday, datetime.min.time(), tzinfo=LOCAL_TZ))
        range_end = to_utc_text(datetime.combine(until + timedelta(days=1), datetime.min.time(), tzinfo=LOCAL_TZ))
        runs = fetch_runs(conn, range_start, range_end)
        for run in runs:
            run["hr"] = run_heart_metrics(conn, run["start_text"], run["end_text"])

    notes.append("仅统计手表同步的跑步记录（workout_type=37）；未戴表/自述跑步见下方训练笔录。")

    lines = [
        f"跑步视图 {first_monday.isoformat()} ~ {until.isoformat()}（近 {weeks} 个自然周，本地时间），生成于 {now.strftime('%m-%d %H:%M')}。",
        *notes,
        "",
        "### 按周汇总（跑量骨架 × 同期精力分）",
        "",
        "| 自然周 | 次数 | 周跑量 | 较上周 | 总时长 | 最长单次 | 最长连跑 | 周均精力 早/白/晚 |",
        "|---|---|---|---|---|---|---|---|",
    ]

    runs_by_week: dict[date, list[dict]] = defaultdict(list)
    for run in runs:
        runs_by_week[week_monday(run["day"])].append(run)

    prev_week_km: float | None = None
    rendered_weeks = 0
    for idx in range(weeks):
        monday = first_monday + timedelta(days=7 * idx)
        sunday = monday + timedelta(days=6)
        w_runs = runs_by_week.get(monday, [])
        is_current = monday == current_monday
        # 跳过最早还没开始跑步前的全空周；一旦进入有跑周或近两周就连续展示
        if not w_runs and rendered_weeks == 0 and idx < weeks - 2:
            prev_week_km = 0.0
            continue
        rendered_weeks += 1

        total_km = sum((r["distance_meters"] or 0.0) for r in w_runs) / 1000.0
        total_min = sum(r["duration_seconds"] for r in w_runs) / 60.0
        longest_km = max(((r["distance_meters"] or 0.0) for r in w_runs), default=0.0) / 1000.0
        streak = max_consecutive_days({r["day"] for r in w_runs})
        energy_text = load_week_energy(ledger_dir, monday, min(sunday, until))

        if is_current and until < sunday:
            delta_text = "进行中"
        elif prev_week_km is not None and prev_week_km > 0 and total_km > 0:
            pct = round((total_km - prev_week_km) / prev_week_km * 100)
            delta_text = f"{pct:+d}%"
        else:
            delta_text = MISSING

        label = f"{monday.strftime('%m-%d')}~{sunday.strftime('%m-%d')}" + ("（本周）" if is_current else "")
        km_cell = f"{total_km:.1f} km" if total_km > 0 else MISSING
        dur_cell = f"{round(total_min)}′" if w_runs else MISSING
        long_cell = f"{longest_km:.1f} km" if longest_km > 0 else MISSING
        streak_cell = f"{streak} 天" if streak else MISSING
        lines.append(
            f"| {label} | {len(w_runs)} 次 | {km_cell} | {delta_text} | {dur_cell} | {long_cell} | {streak_cell} | {energy_text} |"
        )
        prev_week_km = total_km

    lines.extend(["", "### 单次跑步明细（由近到远）", ""])
    if not runs:
        lines.append("时间窗内暂无手表同步的跑步记录。")
    else:
        lines.extend(
            [
                "| 日期 | 时长 | 距离 | 配速 | 均/高心率 | 前半→后半（漂移） | 效率（米/跳） | 跑后回落 |",
                "|---|---|---|---|---|---|---|---|",
            ]
        )
        for run in reversed(runs):
            weekday = "一二三四五六日"[run["day"].weekday()]
            when = f"{run['start_local'].strftime('%m-%d')} 周{weekday} {run['start_local'].strftime('%H:%M')}"
            dur_min = run["duration_seconds"] / 60.0
            dist_m = run["distance_meters"]
            dist_text = f"{dist_m / 1000.0:.2f} km" if dist_m else MISSING
            pace_text = format_pace(run["duration_seconds"], dist_m)
            hr = run["hr"]
            hr_text = f"{round(hr['avg'])}/{hr['max']}" if hr["avg"] is not None else MISSING
            if hr["h1"] is not None and hr["h2"] is not None:
                drift_text = f"{hr['h1']}→{hr['h2']} ({hr['drift']:+d})"
            else:
                drift_text = MISSING
            if dist_m and hr["avg"] and dur_min > 0:
                eff_text = f"{dist_m / (hr['avg'] * dur_min):.2f}"
            else:
                eff_text = MISSING
            hrr_text = f"↘{hr['hrr']}" if hr["hrr"] is not None else f"↘{MISSING}"
            lines.append(
                f"| {when} | {round(dur_min)}′ | {dist_text} | {pace_text} | {hr_text} | {drift_text} | {eff_text} | {hrr_text} |"
            )

    lines.extend(
        [
            "",
            "口径说明：时长优先取手表有效运动时长（不含中途暂停）；前半→后半（漂移）在 10′ 以上跑步里跳过前 3′ 起跑爬坡，看配速稳不稳、有氧扛不扛得住；效率（米/跳）= 距离 ÷ 总心跳，同地形同体感下几周缓升代表有氧底子变厚，不依赖最大心率公式。",
        ]
    )

    if conn is not None:
        clues = running_clues(conn, until)
        if clues:
            lines.append("")
            lines.append("跑步相关基线线索：")
            lines.extend(f"- {c}" for c in clues)

    log = log_path.expanduser()
    if log.is_file():
        tail = [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()][-LOG_TAIL_LINES:]
        if tail:
            lines.append("")
            lines.append("训练笔录（含未戴表/自述跑步，最近几条）：")
            lines.extend(tail)

    if conn is not None:
        conn.close()
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="打印最近几周的跑步周跑量、单次配速、心率漂移、有氧效率与同期精力分")
    parser.add_argument("--weeks", type=int, default=6, help="往回看几个自然周（默认 6）")
    parser.add_argument("--until", type=date.fromisoformat, default=datetime.now(LOCAL_TZ).date(), help="看到哪一天（默认今天）")
    parser.add_argument("--db", type=Path, default=Path(os.environ.get("SOMA_HEALTH_DB", str(DEFAULT_DB))), help="receiver SQLite 路径")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER, help="精力分目录")
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG, help="训练笔录")
    args = parser.parse_args()
    if args.weeks < 1:
        parser.error("--weeks 至少是 1")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    print(render(max(args.weeks, 1), args.until, args.db, args.ledger, args.log))
    return 0


if __name__ == "__main__":
    sys.exit(main())
