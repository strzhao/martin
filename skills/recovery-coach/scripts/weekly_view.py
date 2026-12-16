#!/usr/bin/env python3
"""把最近几天的睡眠、训练强度、步数、静息心率、精力分排成一张表（周视图）。

用法（任意目录）：

    python3 weekly_view.py [--days 10] [--until 2026-12-13]

读三处，全部只读：

- receiver 的 SQLite：睡眠段、锻炼、心率序列、步数、静息心率
- ~/workspace/recovery-coach/ledger/<日期>.json：精力分
- ~/workspace/recovery-coach/training-log.md：训练笔录，原样带出末尾几行

日界一律按本地时间（Asia/Shanghai）。缺的数据显示为「—」，不补、不猜。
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

# 跑后心率恢复取「锻炼结束后 60 秒」附近最近的一个心率样本。手表在锻炼里约几秒一个样本、
# 结束后还会续录几分钟，±20 秒既兜得住采样间隔，又不会把更晚的读数当成 60 秒那一刻。
HRR_OFFSET_SECONDS = 60
HRR_TOLERANCE_SECONDS = 20
# 一天没有新样本就在表头提示：在家时同步间隔是几小时，更久多半是人出门、手机不在家里的网络
STALE_AFTER_HOURS = 24
LOG_TAIL_LINES = 8
MISSING = "—"

# workouts.workout_type 是 Apple HKWorkoutActivityType 的十进制码，口径同 references/data-tools.md
WORKOUT_TYPES = {
    37: "跑", 52: "走", 13: "骑", 46: "游", 50: "器械力量", 20: "自重力量", 16: "椭圆机",
    35: "划船", 11: "综合", 63: "HIIT", 57: "瑜伽", 62: "拉伸", 59: "核心", 24: "徒步",
}


def parse_utc(text: str) -> datetime:
    """库里时间是 UTC 的 ISO 文本；不带时区的当作 UTC。"""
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


def fetch_scalar_sum(conn: sqlite3.Connection, type_code: str, start: str, end: str) -> list[float]:
    try:
        rows = conn.execute(
            "SELECT value FROM samples WHERE type_code = ? AND start_time >= ? AND start_time < ?",
            (type_code, start, end),
        ).fetchall()
    except sqlite3.Error:
        return []
    return [float(row[0]) for row in rows if row[0] is not None]


def native_workout_hrr(conn: sqlite3.Connection, end: str) -> int | None:
    """优先取 Apple Watch 原生 heart_rate_recovery_one_minute（锻炼结束前后 5 分钟内）。"""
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


def workout_heart_rate(conn: sqlite3.Connection, start: str, end: str) -> dict:
    """一次锻炼的平均/最高心率，以及结束后 60 秒的回落。缺哪项哪项为 None。"""
    try:
        rows = conn.execute(
            "SELECT start_time, value FROM samples WHERE type_code = 'heart_rate' "
            "AND start_time >= ? AND start_time <= ? ORDER BY start_time",
            (start, to_utc_text(parse_utc(end) + timedelta(seconds=HRR_OFFSET_SECONDS + HRR_TOLERANCE_SECONDS))),
        ).fetchall()
    except sqlite3.Error:
        rows = []
    inside = [(parse_utc(ts), float(value)) for ts, value in rows if parse_utc(ts) <= parse_utc(end)]
    native_hrr = native_workout_hrr(conn, end)
    if not inside:
        return {"avg": None, "max": None, "hrr": native_hrr}
    hrr = native_hrr
    if hrr is None:
        end_moment = parse_utc(end)
        target = end_moment + timedelta(seconds=HRR_OFFSET_SECONDS)
        later = [
            (moment, value) for moment, value in ((parse_utc(ts), float(v)) for ts, v in rows)
            if abs((moment - target).total_seconds()) <= HRR_TOLERANCE_SECONDS
        ]
        if later:
            nearest = min(later, key=lambda item: abs((item[0] - target).total_seconds()))
            hrr = round(inside[-1][1] - nearest[1])
    values = [value for _, value in inside]
    return {"avg": round(sum(values) / len(values)), "max": round(max(values)), "hrr": hrr}


def extra_metric_clues(conn: sqlite3.Connection, until: date) -> list[str]:
    """有数据才打印的补充线索：VO2max、步行心率、户外日照、呼吸扰动、耳机音量。"""
    clues: list[str] = []
    end_utc = to_utc_text(datetime.combine(until + timedelta(days=1), datetime.min.time(), tzinfo=LOCAL_TZ))
    start_7d = to_utc_text(datetime.combine(until - timedelta(days=6), datetime.min.time(), tzinfo=LOCAL_TZ))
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
            f"VO2max 最新 {latest_val:.1f} mL/kg/min（{latest_ts.astimezone(LOCAL_TZ).strftime('%m-%d')}）{delta}——手表绝对值偏低约 5–6，只看趋势"
        )

    walk_vals = fetch_scalar_sum(conn, "walking_heart_rate_average", start_7d, end_utc)
    if walk_vals:
        clues.append(f"步行平均心率（近 7 天均值）：{round(sum(walk_vals) / len(walk_vals))} bpm")

    daylight_days: list[tuple[date, float]] = []
    for offset in range(7):
        day = until - timedelta(days=6 - offset)
        ds = to_utc_text(datetime.combine(day, datetime.min.time(), tzinfo=LOCAL_TZ))
        de = to_utc_text(datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=LOCAL_TZ))
        vals = fetch_scalar_sum(conn, "time_in_daylight", ds, de)
        if vals:
            daylight_days.append((day, sum(vals)))
    if daylight_days:
        avg_min = round(sum(v for _, v in daylight_days) / len(daylight_days))
        last_day, last_min = daylight_days[-1]
        clues.append(f"户外日照（近 {len(daylight_days)} 天有数据）：日均 {avg_min}′，最近 {last_day.strftime('%m-%d')} {round(last_min)}′")

    breath_vals = fetch_scalar_sum(conn, "sleeping_breathing_disturbances", start_7d, end_utc)
    if breath_vals:
        clues.append(
            f"睡眠呼吸扰动（近 7 天 {len(breath_vals)} 条）：均值 {sum(breath_vals) / len(breath_vals):.1f}，最高 {max(breath_vals):.1f}"
        )

    hp_vals = fetch_scalar_sum(conn, "headphone_audio_exposure", start_7d, end_utc)
    if hp_vals:
        clues.append(f"耳机音量（近 7 天均值）：{sum(hp_vals) / len(hp_vals):.1f} dBASPL")

    return clues


def workout_name(workout_type: object) -> str:
    """workout_type 列没有类型约束，读出来可能是整数也可能是文本。"""
    try:
        return WORKOUT_TYPES.get(int(workout_type), "练")
    except (TypeError, ValueError):
        return "练"


def format_duration(minutes: float) -> str:
    return f"{int(round(minutes))}′"


def format_clock(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).strftime("%H:%M")


def relative_day(moment: datetime, now: datetime) -> str:
    """把时间点说成「今天 / 昨天 / 前天 / N 天前」——相对日期让脚本算，省得读表的人换算出错。"""
    days = (now.astimezone(LOCAL_TZ).date() - moment.astimezone(LOCAL_TZ).date()).days
    if days <= 0:
        return "今天"
    return {1: "昨天", 2: "前天"}.get(days, f"{days} 天前")


def format_hours(minutes: float) -> str:
    hours, rest = divmod(int(round(minutes)), 60)
    return f"{hours}h{rest:02d}"


def render(days: int, until: date, db_path: Path, ledger_dir: Path, log_path: Path, now: datetime | None = None) -> str:
    now = now or datetime.now(LOCAL_TZ)
    first_day = until - timedelta(days=days - 1)
    conn = open_db(db_path)
    notes: list[str] = []

    sleep_by_day: dict[date, tuple] = {}
    workouts_by_day: dict[date, list] = defaultdict(list)
    steps_by_day: dict[date, float] = defaultdict(float)
    resting_by_day: dict[date, list] = defaultdict(list)

    if conn is None:
        notes.append(f"健康库读不到（{db_path.expanduser()}），睡眠、训练、步数、静息心率这几列留空。")
    else:
        range_start = to_utc_text(datetime.combine(first_day, datetime.min.time(), tzinfo=LOCAL_TZ))
        range_end = to_utc_text(datetime.combine(until + timedelta(days=1), datetime.min.time(), tzinfo=LOCAL_TZ))
        try:
            sessions = conn.execute(
                "SELECT start_time, end_time FROM sleep_sessions WHERE end_time > ? AND start_time < ?",
                (range_start, range_end),
            ).fetchall()
        except sqlite3.Error:
            sessions = []
        for start_text, end_text in sessions:
            start, end = parse_utc(start_text), parse_utc(end_text)
            day = end.astimezone(LOCAL_TZ).date()
            if not first_day <= day <= until:
                continue
            minutes = (end - start).total_seconds() / 60
            # 一天里可能有小睡和碎片段，取最长的一段当「那晚的觉」
            if day not in sleep_by_day or minutes > sleep_by_day[day][2]:
                sleep_by_day[day] = (start, end, minutes)

        try:
            workouts = conn.execute(
                "SELECT workout_type, start_time, end_time FROM workouts WHERE start_time >= ? AND start_time < ?",
                (range_start, range_end),
            ).fetchall()
        except sqlite3.Error:
            workouts = []
        for workout_type, start_text, end_text in workouts:
            start, end = parse_utc(start_text), parse_utc(end_text)
            workouts_by_day[start.astimezone(LOCAL_TZ).date()].append((workout_type, start_text, end_text))

        latest = latest_sample_time(conn)
        if latest is None:
            notes.append("健康库里还没有任何样本。")
        else:
            age_hours = (now - latest.astimezone(LOCAL_TZ)).total_seconds() / 3600
            freshness = f"数据截至 {latest.astimezone(LOCAL_TZ).strftime('%m-%d %H:%M')}（{relative_day(latest, now)}）"
            if age_hours > STALE_AFTER_HOURS:
                freshness += f"，已经 {age_hours / 24:.1f} 天没更新——数据晚到是常态，不代表他没戴表"
            notes.append(freshness)

        for offset in range(days):
            day = first_day + timedelta(days=offset)
            day_start = to_utc_text(datetime.combine(day, datetime.min.time(), tzinfo=LOCAL_TZ))
            day_end = to_utc_text(datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=LOCAL_TZ))
            steps = fetch_scalar_sum(conn, "steps", day_start, day_end)
            steps_by_day[day] = sum(steps) if steps else 0.0
            resting_by_day[day] = fetch_scalar_sum(conn, "resting_heart_rate", day_start, day_end)

    def energy_cell(day: date) -> str:
        path = ledger_dir.expanduser() / f"{day.isoformat()}.json"
        if not path.is_file():
            return "/".join([MISSING] * 3)
        try:
            energy = json.loads(path.read_text(encoding="utf-8")).get("energy")
        except (OSError, ValueError):
            return "/".join([MISSING] * 3)
        if isinstance(energy, dict):
            parts = [energy.get(key) for key in ("morning", "day", "evening")]
            return "/".join(str(int(part)) if isinstance(part, (int, float)) else MISSING for part in parts)
        if isinstance(energy, (int, float)):
            return f"{int(energy)}（旧格式）"
        return "/".join([MISSING] * 3)

    def sleep_cell(day: date) -> tuple[str, str]:
        if day not in sleep_by_day:
            return MISSING, MISSING
        start, end, minutes = sleep_by_day[day]
        return f"{format_clock(start)}→{format_clock(end)}", format_hours(minutes)

    def workout_cell(day: date) -> str:
        if conn is None or day not in workouts_by_day or not workouts_by_day[day]:
            return MISSING
        parts = []
        for workout_type, start_text, end_text in sorted(workouts_by_day[day], key=lambda item: item[1]):
            minutes = (parse_utc(end_text) - parse_utc(start_text)).total_seconds() / 60
            rate = workout_heart_rate(conn, start_text, end_text)
            name = workout_name(workout_type)
            text = f"{name} {format_duration(minutes)}"
            if rate["avg"] is not None:
                text += f" {rate['avg']}/{rate['max']} ↘{rate['hrr'] if rate['hrr'] is not None else MISSING}"
            parts.append(text)
        return " + ".join(parts)

    lines = [
        f"周视图 {first_day.isoformat()} ~ {until.isoformat()}（本地时间），生成于 {now.strftime('%m-%d %H:%M')}。",
        *notes,
        "",
        "| 日期 | 就寝→起床 | 睡眠 | 训练 | 步数 | 静息心率 | 精力 早/白/晚 |",
        "|---|---|---|---|---|---|---|",
    ]
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        bedtime, slept = sleep_cell(day)
        steps = int(steps_by_day.get(day, 0)) if day in steps_by_day else 0
        resting = resting_by_day.get(day) or []
        resting_text = f"{round(sum(resting) / len(resting))}" if resting else MISSING
        weekday = "一二三四五六日"[day.weekday()]
        lines.append(
            f"| {day.strftime('%m-%d')} 周{weekday} | {bedtime} | {slept} | {workout_cell(day)} | "
            f"{steps if steps else MISSING} | {resting_text} | {energy_cell(day)} |"
        )
    lines.append("")
    lines.append("训练列 = 项目 时长 平均/最高心率 ↘锻炼结束后 60 秒的心率回落（记录里带了放松走时，这个数偏小，不作数）。")

    if conn is not None:
        clues = extra_metric_clues(conn, until)
        if clues:
            lines.append("")
            lines.append("补充线索（手表新增指标，有数据才出现）：")
            lines.extend(f"- {c}" for c in clues)

    log = log_path.expanduser()
    if log.is_file():
        tail = [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()][-LOG_TAIL_LINES:]
        if tail:
            lines.append("")
            lines.append("训练笔录（他在对话里说的，最近几条）：")
            lines.extend(tail)
    if conn is not None:
        conn.close()
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="打印最近几天的睡眠 / 训练强度 / 步数 / 静息心率 / 精力分")
    parser.add_argument("--days", type=int, default=10, help="往回看几天（默认 10）")
    parser.add_argument("--until", type=date.fromisoformat, default=datetime.now(LOCAL_TZ).date(), help="看到哪一天（默认今天）")
    parser.add_argument("--db", type=Path, default=Path(os.environ.get("SOMA_HEALTH_DB", str(DEFAULT_DB))), help="receiver SQLite 路径")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER, help="精力分目录")
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG, help="训练笔录")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days 至少是 1")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    print(render(max(args.days, 1), args.until, args.db, args.ledger, args.log))
    return 0


if __name__ == "__main__":
    sys.exit(main())
