#!/usr/bin/env python3
"""running_view.py 的自测，零依赖：

    python3 scripts/test_running_view.py
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).with_name("running_view.py")
_spec = importlib.util.spec_from_file_location("running_view", SCRIPT)
running_view = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(running_view)

LOCAL = timezone(timedelta(hours=8))
UNTIL = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 10, 30, tzinfo=LOCAL)


def build_db(path: Path) -> None:
    """两周跑步记录：前一周 1 次 4km，上周 2 次（4.5km + 5.5km 连续两天），带心率与原生 HRR。"""
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE samples (sample_id INTEGER PRIMARY KEY, type_code TEXT, start_time TEXT, end_time TEXT, value REAL);
        CREATE TABLE workouts (
            workout_id INTEGER PRIMARY KEY,
            workout_type INTEGER,
            start_time TEXT,
            end_time TEXT,
            duration_seconds REAL,
            distance_meters REAL
        );
        """
    )
    workouts = [
        # 上上周周日 12-06 08:00 (UTC 00:00) 跑 28 分钟 4.0km (配速 7'00")
        (37, "2026-12-06T00:00:00Z", "2026-12-06T00:28:00Z", 1680.0, 4000.0),
        # 上周周四 12-10 08:00 跑 30 分钟 4.5km (配速 6'40")，实际 wall clock 35 分钟（含暂停）
        (37, "2026-12-10T00:00:00Z", "2026-12-10T00:35:00Z", 1800.0, 4500.0),
        # 上周周五 12-11 08:00 跑 33 分钟 5.5km (配速 6'00")
        (37, "2026-12-11T00:00:00Z", "2026-12-11T00:33:00Z", 1980.0, 5500.0),
        # 步行不该混进跑步表
        (52, "2026-12-11T10:00:00Z", "2026-12-11T10:20:00Z", 1200.0, 1500.0),
    ]
    conn.executemany(
        "INSERT INTO workouts(workout_type, start_time, end_time, duration_seconds, distance_meters) VALUES (?, ?, ?, ?, ?)",
        workouts,
    )
    samples = [
        # 12-11 跑步心率：前 3 分钟热身 125，前半稳态 144，后半稳态 164 (+20)，跑后原生 HRR = 22
        ("heart_rate", "2026-12-11T00:01:00Z", "2026-12-11T00:01:00Z", 125),
        ("heart_rate", "2026-12-11T00:08:00Z", "2026-12-11T00:08:00Z", 142),
        ("heart_rate", "2026-12-11T00:14:00Z", "2026-12-11T00:14:00Z", 146),
        ("heart_rate", "2026-12-11T00:22:00Z", "2026-12-11T00:22:00Z", 162),
        ("heart_rate", "2026-12-11T00:30:00Z", "2026-12-11T00:30:00Z", 166),
        ("heart_rate_recovery_one_minute", "2026-12-11T00:34:00Z", "2026-12-11T00:34:00Z", 22),
        # 12-10 跑步心率：简单 60s 序列回退 HRR = 160 - 145 = 15
        ("heart_rate", "2026-12-10T00:10:00Z", "2026-12-10T00:10:00Z", 150),
        ("heart_rate", "2026-12-10T00:34:50Z", "2026-12-10T00:34:50Z", 160),
        ("heart_rate", "2026-12-10T00:36:00Z", "2026-12-10T00:36:00Z", 145),
        # VO2max & 静息心率
        ("vo2_max", "2026-12-11T00:35:00Z", "2026-12-11T00:35:00Z", 41.5),
        ("resting_heart_rate", "2026-12-11T00:00:00Z", "2026-12-11T00:00:00Z", 62),
        # 最新样本用于新鲜度
        ("steps", "2026-12-14T01:00:00Z", "2026-12-14T01:05:00Z", 300),
    ]
    conn.executemany(
        "INSERT INTO samples(type_code, start_time, end_time, value) VALUES (?, ?, ?, ?)",
        samples,
    )
    conn.commit()
    conn.close()


class RunningViewTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db = self.root / "health.sqlite"
        self.ledger = self.root / "ledger"
        self.ledger.mkdir()
        self.log = self.root / "training-log.md"
        self.log.write_text("- 2026-12-13 晨跑 4km（自述，未戴表）\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_ledger(self, day: str, m: int, d: int, e: int) -> None:
        (self.ledger / f"{day}.json").write_text(
            json.dumps({"date": day, "energy": {"morning": m, "day": d, "evening": e}}),
            encoding="utf-8",
        )

    def test_weekly_rollup_and_per_run_metrics(self) -> None:
        build_db(self.db)
        self.write_ledger("2026-12-10", 5, 4, 3)
        self.write_ledger("2026-12-11", 5, 4, 2)
        text = running_view.render(4, UNTIL, self.db, self.ledger, self.log, now=NOW)

        # 上周（12-07~12-13）：2 次，10.0 km，较前周 4.0 km 为 +150%，最长 5.5 km，连跑 2 天，精力 5.0/4.0/2.5
        self.assertIn("| 12-07~12-13 | 2 次 | 10.0 km | +150% | 63′ | 5.5 km | 2 天 | 5.0/4.0/2.5 |", text)
        # 本周（12-14~12-20）还在进行中
        self.assertIn("| 12-14~12-20（本周） | 0 次 | — | 进行中 |", text)
        # 12-11 明细：有效时长 33′、5.50 km、6′00″、跳过前 3′ 后漂移 144→164 (+20)、原生 HRR ↘22
        self.assertIn("| 12-11 周五 08:00 | 33′ | 5.50 km | 6′00″ | 148/166 | 144→164 (+20) | 1.12 | ↘22 |", text)
        # 12-10 明细：有效时长 30′（不是 35′ wall clock），配速 6′40″，序列回退 HRR ↘15
        self.assertIn("| 12-10 周四 08:00 | 30′ | 4.50 km | 6′40″ | 155/160 |", text)
        self.assertIn("↘15", text)
        # 步行不进入跑步明细
        self.assertNotIn("1.50 km", text)
        # VO2max 与训练笔录
        self.assertIn("VO2max 最新 41.5", text)
        self.assertIn("晨跑 4km（自述，未戴表）", text)

    def test_missing_database_degrades_gracefully(self) -> None:
        text = running_view.render(2, UNTIL, self.db, self.ledger, self.log, now=NOW)
        self.assertIn("健康库读不到", text)
        self.assertIn("暂无手表同步的跑步记录", text)
        self.assertIn("晨跑 4km（自述，未戴表）", text)

    def test_minimal_workouts_schema_without_duration_or_distance(self) -> None:
        conn = sqlite3.connect(self.db)
        conn.executescript(
            """
            CREATE TABLE samples (sample_id INTEGER PRIMARY KEY, type_code TEXT, start_time TEXT, end_time TEXT, value REAL);
            CREATE TABLE workouts (workout_id INTEGER PRIMARY KEY, workout_type INTEGER, start_time TEXT, end_time TEXT);
            """
        )
        conn.execute(
            "INSERT INTO workouts(workout_type, start_time, end_time) VALUES (?, ?, ?)",
            (37, "2026-12-12T00:00:00Z", "2026-12-12T00:30:00Z"),
        )
        conn.commit()
        conn.close()
        text = running_view.render(2, UNTIL, self.db, self.ledger, self.log, now=NOW)
        self.assertIn("| 12-12 周六 08:00 | 30′ | — | — | — | — | — | ↘— |", text)

    def test_format_pace_and_streak_helpers(self) -> None:
        self.assertEqual("6′30″", running_view.format_pace(1950, 5000))
        self.assertEqual("—", running_view.format_pace(1950, 0))
        self.assertEqual("—", running_view.format_pace(0, 5000))
        self.assertEqual(
            3,
            running_view.max_consecutive_days({date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 13)}),
        )


if __name__ == "__main__":
    unittest.main()
