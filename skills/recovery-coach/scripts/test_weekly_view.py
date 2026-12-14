#!/usr/bin/env python3
"""weekly_view.py 的自测，零依赖：

    python3 scripts/test_weekly_view.py
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).with_name("weekly_view.py")
_spec = importlib.util.spec_from_file_location("weekly_view", SCRIPT)
weekly_view = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(weekly_view)

LOCAL = timezone(timedelta(hours=8))
UNTIL = date(2026, 12, 12)
NOW = datetime(2026, 12, 12, 22, 0, tzinfo=LOCAL)


def build_db(path: Path, *, recovery_sample: bool = True, heart_rate: bool = True) -> None:
    """一个最小的 receiver 库：12-12 那晚的觉、一次晨跑、步数、静息心率。"""
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE samples (sample_id INTEGER PRIMARY KEY, type_code TEXT, start_time TEXT, end_time TEXT, value REAL);
        CREATE TABLE sleep_sessions (sleep_session_id INTEGER PRIMARY KEY, start_time TEXT, end_time TEXT);
        CREATE TABLE workouts (workout_id INTEGER PRIMARY KEY, workout_type INTEGER, start_time TEXT, end_time TEXT);
        """
    )
    samples = [
        # 步数：本地 12-12 上午 9 点、下午 6 点各一段
        ("steps", "2026-12-12T01:00:00Z", "2026-12-12T01:05:00Z", 500),
        ("steps", "2026-12-12T10:00:00Z", "2026-12-12T10:05:00Z", 300),
        # 静息心率：本地 12-12 早上 7:10
        ("resting_heart_rate", "2026-12-11T23:10:00Z", "2026-12-11T23:10:00Z", 63),
    ]
    if heart_rate:
        samples += [
            # 晨跑里的三个读数 + 结束后 60 秒、120 秒的恢复读数
            ("heart_rate", "2026-12-12T01:00:00Z", "2026-12-12T01:00:00Z", 150),
            ("heart_rate", "2026-12-12T01:20:00Z", "2026-12-12T01:20:00Z", 160),
            ("heart_rate", "2026-12-12T01:35:10Z", "2026-12-12T01:35:10Z", 154),
            ("heart_rate", "2026-12-12T01:37:14Z", "2026-12-12T01:37:14Z", 145),
        ]
        if recovery_sample:
            samples.append(("heart_rate", "2026-12-12T01:36:14Z", "2026-12-12T01:36:14Z", 146))
    conn.executemany("INSERT INTO samples(type_code, start_time, end_time, value) VALUES (?, ?, ?, ?)", samples)
    conn.executemany(
        "INSERT INTO sleep_sessions(start_time, end_time) VALUES (?, ?)",
        [
            # 本地 12-11 23:45 睡、12-12 07:56 醒
            ("2026-12-11T15:45:00Z", "2026-12-11T23:56:00Z"),
            # 本地 12-12 下午的一段小睡，不该被当成那晚的觉
            ("2026-12-12T06:10:00Z", "2026-12-12T06:40:00Z"),
        ],
    )
    conn.execute(
        "INSERT INTO workouts(workout_type, start_time, end_time) VALUES (?, ?, ?)",
        (37, "2026-12-12T00:57:30Z", "2026-12-12T01:35:14Z"),
    )
    conn.commit()
    conn.close()


class WeeklyViewTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db = self.root / "health.sqlite"
        self.ledger = self.root / "ledger"
        self.ledger.mkdir()
        self.log = self.root / "training-log.md"
        self.log.write_text("- 2026-12-12 晨跑 5.7km，腿有点沉\n\n- 2026-12-11 晨跑 4.5km，轻松\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_ledger(self, day: str, energy: object) -> None:
        (self.ledger / f"{day}.json").write_text(
            json.dumps({"date": day, "energy": energy, "note": ""}), encoding="utf-8"
        )

    def render(self, now: datetime = NOW, days: int = 2, until: date = UNTIL) -> str:
        return weekly_view.render(days, until, self.db, self.ledger, self.log, now=now)

    def test_full_row_joins_sleep_run_steps_and_energy(self) -> None:
        build_db(self.db)
        self.write_ledger("2026-12-12", {"morning": 5, "day": 4, "evening": 3})
        text = self.render()
        self.assertIn("周视图 2026-12-11 ~ 2026-12-12", text)
        self.assertIn("数据截至 12-12 18:05（今天）", text)
        self.assertNotIn("没更新", text)
        self.assertIn("| 12-12 周六 | 23:45→07:56 | 8h11 | 跑 38′ 155/160 ↘8 | 800 | 63 | 5/4/3 |", text)
        # 前一天什么都没有：全部留空，不猜
        self.assertIn("| 12-11 周五 | — | — | — | — | — | —/—/— |", text)
        self.assertIn("训练笔录", text)
        self.assertIn("- 2026-12-11 晨跑 4.5km，轻松", text)

    def test_recovery_column_empty_without_a_sample_sixty_seconds_later(self) -> None:
        build_db(self.db, recovery_sample=False)
        self.assertIn("↘—", self.render())

    def test_run_without_heart_rate_shows_duration_only(self) -> None:
        build_db(self.db, heart_rate=False)
        self.assertIn("跑 38′ |", self.render())

    def test_stale_data_is_flagged_without_blaming_anyone(self) -> None:
        build_db(self.db)
        later = datetime(2026, 12, 14, 10, 5, tzinfo=LOCAL)  # 最后一个样本停在 12-12 18:05，离它 40 小时
        self.assertIn("数据截至 12-12 18:05（前天），已经 1.7 天没更新", self.render(now=later))
        self.assertEqual("昨天", weekly_view.relative_day(datetime(2026, 12, 13, 9, 0, tzinfo=LOCAL), later))
        self.assertEqual("4 天前", weekly_view.relative_day(datetime(2026, 12, 10, 9, 0, tzinfo=LOCAL), later))

    def test_missing_database_still_prints_energy(self) -> None:
        self.write_ledger("2026-12-12", {"morning": 5, "day": 4, "evening": 3})
        text = self.render()
        self.assertIn("健康库读不到", text)
        self.assertIn("| — | — | — | — | — | 5/4/3 |", text)

    def test_old_single_score_ledger_is_labelled(self) -> None:
        self.write_ledger("2026-11-15", 3.0)
        self.assertIn("3（旧格式）", self.render(days=1, until=date(2026, 11, 15)))

    def test_workout_type_accepts_int_text_and_unknown(self) -> None:
        self.assertEqual("跑", weekly_view.workout_name(37))
        self.assertEqual("走", weekly_view.workout_name("52"))
        self.assertEqual("练", weekly_view.workout_name(9999))
        self.assertEqual("练", weekly_view.workout_name(None))

    def test_native_hrr_and_extra_metric_clues_render_when_present(self) -> None:
        build_db(self.db, recovery_sample=False)
        conn = sqlite3.connect(self.db)
        conn.executemany(
            "INSERT INTO samples(type_code, start_time, end_time, value) VALUES (?, ?, ?, ?)",
            [
                ("heart_rate_recovery_one_minute", "2026-12-12T01:36:20Z", "2026-12-12T01:36:20Z", 24),
                ("vo2_max", "2026-12-12T01:35:00Z", "2026-12-12T01:35:00Z", 42.3),
                ("walking_heart_rate_average", "2026-12-12T04:00:00Z", "2026-12-12T04:00:00Z", 96),
                ("time_in_daylight", "2026-12-12T01:00:00Z", "2026-12-12T01:35:00Z", 35),
                ("sleeping_breathing_disturbances", "2026-12-11T23:56:00Z", "2026-12-11T23:56:00Z", 2.4),
                ("headphone_audio_exposure", "2026-12-12T02:00:00Z", "2026-12-12T02:30:00Z", 71.2),
            ],
        )
        conn.commit()
        conn.close()
        text = self.render()
        self.assertIn("↘24", text)
        self.assertIn("补充线索", text)
        self.assertIn("VO2max 最新 42.3 mL/kg/min", text)
        self.assertIn("步行平均心率（近 7 天均值）：96 bpm", text)
        self.assertIn("户外日照", text)
        self.assertIn("睡眠呼吸扰动", text)
        self.assertIn("耳机音量（近 7 天均值）：71.2 dBASPL", text)


if __name__ == "__main__":
    unittest.main()
