#!/usr/bin/env python3
"""把最近几周的跑步记录与周跑量骨架、单次跳幅护栏、步频/步长、心率曲线与区间、同期精力分排成跑步视图。

用法（任意目录）：

    python3 running_view.py [--weeks 6] [--until 2026-12-14]

读三处，全部只读：

- receiver 的 SQLite：跑步锻炼（workout_type=37）、心率序列、3 秒步数段、跑后 1 分钟心率恢复、
  前夜睡眠段、VO2max、步行心率、静息心率
- ~/workspace/recovery-coach/ledger/<日期>.json：每周平均精力分（早/白/晚）
- ~/workspace/recovery-coach/training-log.md：训练口述表（RPE / 腿感 / 疼痛 / 跑姿焦点，由
  training_log.py 写入）并到同一天手表那次跑的旁边；没戴表的日子和旧体散文笔录单独列出

日界与自然周（周一~周日）一律按本地时间（Asia/Shanghai）。缺的数据显示为「—」，不补、不猜。
只用 Python 标准库。数据库路径可用环境变量 SOMA_HEALTH_DB 覆盖。
"""
from __future__ import annotations

import argparse
import importlib.util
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
PAUSE_DISPLAY_MIN_SEC = 60  # 墙钟减有效时长 >= 60s 才标注中途暂停
STEP_SEG_MAX_SEC = 10.0     # 过滤掉 10 分钟汇总段，只取跑步实时步数短段（通常 3s）
HR_GAP_CAP_SEC = 30.0       # 算实测心率区间时长时单段间隔上限，防传感器断流失真
HR_BAND_LOW = 145.0         # 不依赖最大心率公式的实测三档分界（bpm）
HR_BAND_HIGH = 160.0
SPIKE_WINDOW_DAYS = 30      # Frandsen 2025 BJSM (PMID 40623829) 单次 vs 近 30 天最长
SPIKE_WARN_PCT = 10
RECENT_STRUCTURE_LIMIT = 6  # 最近几次打印四段心率与区间分布
STALE_AFTER_HOURS = 24
LOG_TAIL_LINES = 8
MISSING = "—"


def _training_log_module():
    """软依赖同目录的 training_log.py；缺了就当口述表为空，只看旧体散文。"""
    try:
        spec = importlib.util.spec_from_file_location("recovery_training_log", Path(__file__).with_name("training_log.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (OSError, AttributeError, ImportError):
        return None


def load_training_log(log_path: Path) -> tuple[dict[date, list[str]], list[str]]:
    """读训练笔录：口述表按日期归并成一格文字；散文行原样返回。文件不存在都返回空。"""
    path = log_path.expanduser()
    if not path.is_file():
        return {}, []
    text = path.read_text(encoding="utf-8")
    module = _training_log_module()
    if module is None:
        legacy = [line for line in text.splitlines() if line.strip().startswith("- ")]
        return {}, legacy
    by_day: dict[date, list[str]] = defaultdict(list)
    for row in module.parse_rows(text):
        try:
            day = date.fromisoformat(row.get("date", ""))
        except ValueError:
            continue
        cell = module.compact(row)
        if not cell:
            cell = f"{row.get('type') or '训练'}（没报感受）"
        if row.get("note"):
            cell += f"（{row['note']}）"
        by_day[day].append(cell)
    return by_day, module.legacy_lines(text)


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


def format_hours(minutes: float) -> str:
    hours, rest = divmod(int(round(minutes)), 60)
    return f"{hours}h{rest:02d}"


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
    """计算单次跑步的均/高心率、前半→后半稳态漂移、四段心率(Q1→Q4)、实测三档分钟数与跑后回落。"""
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
        return {
            "avg": None,
            "max": None,
            "h1": None,
            "h2": None,
            "drift": None,
            "quartiles": None,
            "bands": None,
            "hrr": native_hrr,
        }

    values = [v for _, v in inside]
    avg_hr = sum(values) / len(values)
    max_hr = max(values)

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

    # 四段心率（按时间均分 Q1..Q4，看起跑过冲 / 冬季冷伪迹 / 后程爬升）
    quartiles: list[int] | None = None
    if wall_seconds > 0 and len(inside) >= 4:
        q_buckets: list[list[float]] = [[], [], [], []]
        for t, v in inside:
            frac = (t - t0).total_seconds() / wall_seconds
            idx = min(3, max(0, int(frac * 4)))
            q_buckets[idx].append(v)
        if all(q_buckets):
            quartiles = [round(sum(b) / len(b)) for b in q_buckets]

    # 实测心率三档停留分钟数（按相邻采样间隔加权，单间隔截顶 30s 防断流失真）
    bands: tuple[float, float, float] | None = None
    if len(inside) >= 2:
        b_lo = b_mid = b_hi = 0.0
        for (ta, va), (tb, _) in zip(inside, inside[1:]):
            dt = min(max((tb - ta).total_seconds(), 0.0), HR_GAP_CAP_SEC)
            if va < HR_BAND_LOW:
                b_lo += dt
            elif va <= HR_BAND_HIGH:
                b_mid += dt
            else:
                b_hi += dt
        if (b_lo + b_mid + b_hi) >= 60.0:
            bands = (b_lo / 60.0, b_mid / 60.0, b_hi / 60.0)

    hrr = native_hrr
    if hrr is None:
        target = t1 + timedelta(seconds=HRR_OFFSET_SECONDS)
        later = [(t, v) for t, v in parsed if abs((t - target).total_seconds()) <= HRR_TOLERANCE_SECONDS]
        if later:
            nearest = min(later, key=lambda item: abs((item[0] - target).total_seconds()))
            hrr = round(inside[-1][1] - nearest[1])

    return {
        "avg": avg_hr,
        "max": round(max_hr),
        "h1": h1,
        "h2": h2,
        "drift": drift,
        "quartiles": quartiles,
        "bands": bands,
        "hrr": hrr,
    }


def run_cadence_metrics(
    conn: sqlite3.Connection,
    start: str,
    end: str,
    duration_seconds: float,
    distance_meters: float | None,
) -> dict:
    """从跑步窗内的实时步数短段（<=10s）计算步频、前后半程步频变化与估算步长（cm）。"""
    t0 = parse_utc(start)
    t1 = parse_utc(end)
    try:
        rows = conn.execute(
            "SELECT start_time, end_time, value FROM samples WHERE type_code = 'steps' "
            "AND start_time >= ? AND end_time <= ? ORDER BY start_time",
            (start, end),
        ).fetchall()
    except sqlite3.Error:
        rows = []

    short: list[tuple[datetime, float, float]] = []
    for st, en, val in rows:
        if val is None:
            continue
        a, b = parse_utc(st), parse_utc(en)
        seg_s = (b - a).total_seconds()
        if 0 < seg_s <= STEP_SEG_MAX_SEC:
            short.append((a, float(val), seg_s))

    tot_seg_s = sum(s for _, _, s in short)
    min_needed = min(180.0, duration_seconds * 0.5) if duration_seconds > 0 else 60.0
    if tot_seg_s < min_needed or tot_seg_s <= 0:
        return {"spm": None, "delta": None, "stride_cm": None}

    tot_steps = sum(v for _, v, _ in short)
    spm = tot_steps / (tot_seg_s / 60.0)
    if spm <= 0:
        return {"spm": None, "delta": None, "stride_cm": None}

    mid = t0 + (t1 - t0) / 2
    h1_steps = sum(v for t, v, _ in short if t < mid)
    h1_sec = sum(s for t, _, s in short if t < mid)
    h2_steps = sum(v for t, v, _ in short if t >= mid)
    h2_sec = sum(s for t, _, s in short if t >= mid)
    delta: int | None = None
    if h1_sec >= 60.0 and h2_sec >= 60.0:
        delta = round(h2_steps / (h2_sec / 60.0)) - round(h1_steps / (h1_sec / 60.0))

    stride_cm: int | None = None
    if distance_meters and distance_meters > 0 and duration_seconds > 0:
        est_total_steps = spm * (duration_seconds / 60.0)
        if est_total_steps > 0:
            stride_cm = round((distance_meters / est_total_steps) * 100.0)

    return {"spm": round(spm), "delta": delta, "stride_cm": stride_cm}


def fetch_sleep_by_day(conn: sqlite3.Connection, first_day: date, until: date) -> dict[date, float]:
    """与 weekly_view.py 同口径：按醒来本地日期归属，取当天最长睡眠段分钟数。"""
    range_start = to_utc_text(datetime.combine(first_day - timedelta(days=1), datetime.min.time(), tzinfo=LOCAL_TZ))
    range_end = to_utc_text(datetime.combine(until + timedelta(days=1), datetime.min.time(), tzinfo=LOCAL_TZ))
    try:
        rows = conn.execute(
            "SELECT start_time, end_time FROM sleep_sessions WHERE end_time > ? AND start_time < ?",
            (range_start, range_end),
        ).fetchall()
    except sqlite3.Error:
        return {}
    by_day: dict[date, float] = {}
    for st, en in rows:
        start_dt, end_dt = parse_utc(st), parse_utc(en)
        day = end_dt.astimezone(LOCAL_TZ).date()
        if not first_day <= day <= until:
            continue
        minutes = (end_dt - start_dt).total_seconds() / 60.0
        if minutes > by_day.get(day, 0.0):
            by_day[day] = minutes
    return by_day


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
        wall_sec = max((t1 - t0).total_seconds(), 0.0)
        duration = float(dur_sec) if dur_sec is not None and float(dur_sec) > 0 else wall_sec
        pause_sec = max(wall_sec - duration, 0.0)
        distance = float(dist_m) if dist_m is not None and float(dist_m) > 0 else None
        runs.append(
            {
                "start_text": start_text,
                "end_text": end_text,
                "start_local": t0.astimezone(LOCAL_TZ),
                "day": t0.astimezone(LOCAL_TZ).date(),
                "duration_seconds": duration,
                "wall_seconds": wall_sec,
                "pause_seconds": pause_sec,
                "distance_meters": distance,
            }
        )
    return runs


def compute_30d_spike_tag(run: dict, all_runs: list[dict]) -> str:
    """对照 Frandsen 2025 BJSM (PMID 40623829)：本次距离相对过去 30 天最长单次跑的跳幅。"""
    dist = run["distance_meters"]
    if not dist:
        return ""
    cutoff = run["start_local"] - timedelta(days=SPIKE_WINDOW_DAYS)
    prev_dists = [
        other["distance_meters"]
        for other in all_runs
        if other["distance_meters"]
        and cutoff <= other["start_local"] < run["start_local"]
    ]
    if not prev_dists:
        return "(首次)"
    prev_max = max(prev_dists)
    if dist <= prev_max:
        return "(≤基准)"
    pct = round((dist - prev_max) / prev_max * 100)
    if pct <= 0:
        return "(≤基准)"
    if pct > SPIKE_WARN_PCT:
        return f"(⚠+{pct}%)"
    return f"(+{pct}%)"


def run_splits_and_dynamics(conn: sqlite3.Connection, start: str, end: str) -> dict:
    """读取单次跑步的每公里配速（distance_walking_running）与 Apple Watch 原生动力学/RPE。"""
    t1 = parse_utc(end)
    splits: list[str] = []
    try:
        d_rows = conn.execute(
            "SELECT start_time, end_time, value FROM samples WHERE type_code = 'distance_walking_running' "
            "AND start_time >= ? AND end_time <= ? ORDER BY start_time",
            (start, end),
        ).fetchall()
    except sqlite3.Error:
        d_rows = []

    acc_m = acc_s = 0.0
    for st, en, val in d_rows:
        if val is None or float(val) <= 0:
            continue
        dt = (parse_utc(en) - parse_utc(st)).total_seconds()
        if not (0 < dt <= 120.0):
            continue
        v = float(val)
        acc_m += v
        acc_s += dt
        while acc_m >= 1000.0 - 1e-6:
            over_m = max(acc_m - 1000.0, 0.0)
            frac = over_m / v if v > 0 else 0.0
            split_s = acc_s - dt * frac
            m, s = divmod(round(split_s), 60)
            splits.append(f"{m}′{s:02d}″")
            acc_m = over_m
            acc_s = dt * frac

    def mean_metric(code: str) -> float | None:
        try:
            vals = [
                float(r[0])
                for r in conn.execute(
                    "SELECT value FROM samples WHERE type_code = ? AND start_time >= ? AND start_time <= ?",
                    (code, start, end),
                ).fetchall()
                if r[0] is not None
            ]
        except sqlite3.Error:
            return None
        return sum(vals) / len(vals) if vals else None

    gct_ms = mean_metric("running_ground_contact_time")
    vo_cm = mean_metric("running_vertical_oscillation")
    stride_cm = mean_metric("running_stride_length")
    power_w = mean_metric("running_power")

    # 原生 RPE：优先手动评分 workout_effort_score，缺则回退 watchOS 11 自动预估
    effort_label: str | None = None
    effort_end = to_utc_text(t1 + timedelta(minutes=30))
    for code, prefix in (("workout_effort_score", "RPE "), ("estimated_workout_effort_score", "估RPE ")):
        try:
            row = conn.execute(
                "SELECT value FROM samples WHERE type_code = ? AND start_time >= ? AND start_time <= ? "
                "ORDER BY start_time DESC LIMIT 1",
                (code, start, effort_end),
            ).fetchone()
        except sqlite3.Error:
            row = None
        if row and row[0] is not None:
            val = float(row[0])
            effort_label = f"{prefix}{val:g}"
            break

    return {
        "splits": splits,
        "gct_ms": round(gct_ms) if gct_ms is not None else None,
        "vo_cm": round(vo_cm, 1) if vo_cm is not None else None,
        "stride_cm": round(stride_cm) if stride_cm is not None else None,
        "power_w": round(power_w) if power_w is not None else None,
        "effort": effort_label,
    }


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
    all_runs: list[dict] = []
    runs: list[dict] = []
    sleep_by_day: dict[date, float] = {}
    log_by_day, legacy_lines = load_training_log(log_path)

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
        # 多往前查 30 天，确保窗口内每次跑都有准确的「近 30 天最长基准」
        lookback_start = to_utc_text(
            datetime.combine(first_monday - timedelta(days=SPIKE_WINDOW_DAYS), datetime.min.time(), tzinfo=LOCAL_TZ)
        )
        range_end = to_utc_text(datetime.combine(until + timedelta(days=1), datetime.min.time(), tzinfo=LOCAL_TZ))
        all_runs = fetch_runs(conn, lookback_start, range_end)
        runs = [r for r in all_runs if r["day"] >= first_monday]
        sleep_by_day = fetch_sleep_by_day(conn, first_monday, until)
        for run in runs:
            run["hr"] = run_heart_metrics(conn, run["start_text"], run["end_text"])
            run["cad"] = run_cadence_metrics(
                conn, run["start_text"], run["end_text"], run["duration_seconds"], run["distance_meters"]
            )
            run["dyn"] = run_splits_and_dynamics(conn, run["start_text"], run["end_text"])
            run["spike_tag"] = compute_30d_spike_tag(run, all_runs)
            run["sleep_min"] = sleep_by_day.get(run["day"])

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
                "| 日期 | 时长 | 距离(较30d最长) | 配速 | 均/高心率 | 稳态漂移 | 效率 | 步频/步长 | 回落 | 前夜睡 | 口述 |",
                "|---|---|---|---|---|---|---|---|---|---|---|",
            ]
        )
        for run in reversed(runs):
            weekday = "一二三四五六日"[run["day"].weekday()]
            when = f"{run['start_local'].strftime('%m-%d')} 周{weekday} {run['start_local'].strftime('%H:%M')}"
            dur_min = run["duration_seconds"] / 60.0
            dur_text = f"{round(dur_min)}′"
            if run["pause_seconds"] >= PAUSE_DISPLAY_MIN_SEC:
                dur_text += f"(+停{round(run['pause_seconds'] / 60.0)}′)"
            dist_m = run["distance_meters"]
            dist_text = f"{dist_m / 1000.0:.2f}km{run['spike_tag']}" if dist_m else MISSING
            pace_text = format_pace(run["duration_seconds"], dist_m)
            hr = run["hr"]
            hr_text = f"{round(hr['avg'])}/{hr['max']}" if hr["avg"] is not None else MISSING
            if hr["h1"] is not None and hr["h2"] is not None:
                drift_text = f"{hr['h1']}→{hr['h2']}({hr['drift']:+d})"
            else:
                drift_text = MISSING
            if dist_m and hr["avg"] and dur_min > 0:
                eff_text = f"{dist_m / (hr['avg'] * dur_min):.2f}"
            else:
                eff_text = MISSING
            cad = run["cad"]
            dyn = run["dyn"]
            stride_val = dyn["stride_cm"] if dyn["stride_cm"] is not None else cad["stride_cm"]
            if cad["spm"] is not None:
                delta_part = f"({cad['delta']:+d})" if cad["delta"] is not None else ""
                stride_part = f"/{stride_val}cm" if stride_val is not None else ""
                cad_text = f"{cad['spm']}{delta_part}{stride_part}"
            elif stride_val is not None:
                cad_text = f"—/{stride_val}cm"
            else:
                cad_text = MISSING
            hrr_text = f"↘{hr['hrr']}" if hr["hrr"] is not None else f"↘{MISSING}"
            sleep_text = format_hours(run["sleep_min"]) if run["sleep_min"] else MISSING
            said = "；".join(log_by_day.get(run["day"], [])) or MISSING
            lines.append(
                f"| {when} | {dur_text} | {dist_text} | {pace_text} | {hr_text} | {drift_text} | {eff_text} | {cad_text} | {hrr_text} | {sleep_text} | {said} |"
            )

        # 最近几次的内部结构（四段心率、区间分布、每公里配速、Apple Watch 原生动力学与 RPE）
        struct_lines: list[str] = []
        for run in reversed(runs[-RECENT_STRUCTURE_LIMIT:]):
            hr = run["hr"]
            dyn = run["dyn"]
            parts: list[str] = []
            if hr["quartiles"]:
                parts.append("四段心率 " + "→".join(str(x) for x in hr["quartiles"]))
            if hr["bands"]:
                lo_m, mid_m, hi_m = hr["bands"]
                parts.append(
                    f"心率分布 <{int(HR_BAND_LOW)}:{round(lo_m)}′ / "
                    f"{int(HR_BAND_LOW)}–{int(HR_BAND_HIGH)}:{round(mid_m)}′ / "
                    f">{int(HR_BAND_HIGH)}:{round(hi_m)}′"
                )
            if dyn["splits"]:
                parts.append("每公里 " + "/".join(dyn["splits"]))
            dyn_bits: list[str] = []
            if dyn["gct_ms"] is not None:
                dyn_bits.append(f"触地{dyn['gct_ms']}ms")
            if dyn["vo_cm"] is not None:
                dyn_bits.append(f"振幅{dyn['vo_cm']:.1f}cm")
            if dyn["power_w"] is not None:
                dyn_bits.append(f"功率{dyn['power_w']}W")
            if dyn_bits:
                parts.append("动力学 " + " ".join(dyn_bits))
            if dyn["effort"]:
                parts.append(dyn["effort"])
            if parts:
                struct_lines.append(f"- {run['start_local'].strftime('%m-%d %H:%M')}：{'；'.join(parts)}")
        if struct_lines:
            lines.extend(["", "最近单次内部结构（不依赖最大心率公式）：", *struct_lines])

    lines.extend(
        [
            "",
            "口径说明：时长优先取手表有效运动时长（+停N′=墙钟含中途暂停）；较30d最长按 Frandsen 2025 标出单次超近 30 天最长 >10%（⚠）；稳态漂移在 ≥10′ 跑中跳过前 3′ 起跑爬坡；效率=距离÷总心跳（米/跳）；步频与步长由 3 秒步数短段推算（括号内为后半−前半步频差）；口述=他练完报的 RPE·腿感·疼痛·跑姿焦点（training_log.py），主观感受对负荷的敏感度高于手表，判读先看它。",
        ]
    )

    if conn is not None:
        clues = running_clues(conn, until)
        if clues:
            lines.append("")
            lines.append("跑步相关基线线索：")
            lines.extend(f"- {c}" for c in clues)

    # 口述表里那些没有手表跑步记录的日子（未戴表 / 自述 / 力量课），单独列出来
    watch_days = {run["day"] for run in runs}
    unsynced = [day for day in sorted(log_by_day) if day >= first_monday and day not in watch_days]
    if unsynced or legacy_lines:
        lines.append("")
        lines.append("口述但手表没有对应跑步记录（未戴表 / 力量课 / 其他训练）：")
        for day in unsynced:
            lines.append(f"- {day.isoformat()}：{'；'.join(log_by_day[day])}")
        tail = legacy_lines[-LOG_TAIL_LINES:]
        lines.extend(tail)

    if conn is not None:
        conn.close()
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="打印最近几周的跑步周跑量、单次跳幅、步频步长、心率曲线与同期精力分")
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
