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
    """两周跑步记录：前一周 1 次 4km，上周 2 次（4.5km 含暂停 + 5.5km），带心率、3s 步数段、前夜睡眠与原生 HRR。"""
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
        CREATE TABLE sleep_sessions (
            sleep_session_id INTEGER PRIMARY KEY,
            start_time TEXT,
            end_time TEXT
        );
        """
    )
    workouts = [
        # 上上周周日 12-06 08:00 (UTC 00:00) 跑 28 分钟 4.0km (配速 7'00") -> 首次
        (37, "2026-12-06T00:00:00Z", "2026-12-06T00:28:00Z", 1680.0, 4000.0),
        # 上周周四 12-10 08:00 跑 30 分钟 4.5km (较 4.0km +13% ⚠)，wall clock 35 分钟（+停5′）
        (37, "2026-12-10T00:00:00Z", "2026-12-10T00:35:00Z", 1800.0, 4500.0),
        # 上周周五 12-11 08:00 跑 33 分钟 5.5km (较 4.5km +22% ⚠)
        (37, "2026-12-11T00:00:00Z", "2026-12-11T00:33:00Z", 1980.0, 5500.0),
        # 步行不该混进跑步表
        (52, "2026-12-11T10:00:00Z", "2026-12-11T10:20:00Z", 1200.0, 1500.0),
    ]
    conn.executemany(
        "INSERT INTO workouts(workout_type, start_time, end_time, duration_seconds, distance_meters) VALUES (?, ?, ?, ?, ?)",
        workouts,
    )
    # 12-11 前夜睡眠：23:30~06:45 本地（UTC 15:30~22:45）= 7h15
    conn.execute(
        "INSERT INTO sleep_sessions(start_time, end_time) VALUES (?, ?)",
        ("2026-12-10T15:30:00Z", "2026-12-10T22:45:00Z"),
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
    # 12-11 注入 3s 步数段：前半 160 spm (8步/3s)，后半 150 spm (7.5步/3s) -> 均 155 spm, 差 -10
    base = datetime(2026, 12, 11, 0, 1, 0, tzinfo=timezone.utc)
    for i in range(40):  # 前半 120s
        a = base + timedelta(seconds=3 * i)
        b = a + timedelta(seconds=3)
        samples.append(("steps", a.strftime("%Y-%m-%dT%H:%M:%SZ"), b.strftime("%Y-%m-%dT%H:%M:%SZ"), 8.0))
    base2 = datetime(2026, 12, 11, 0, 20, 0, tzinfo=timezone.utc)
    for i in range(40):  # 后半 120s
        a = base2 + timedelta(seconds=3 * i)
        b = a + timedelta(seconds=3)
        samples.append(("steps", a.strftime("%Y-%m-%dT%H:%M:%SZ"), b.strftime("%Y-%m-%dT%H:%M:%SZ"), 7.5))
    # 混入一条 10 分钟大汇总段，应被过滤不影响步频
    samples.append(("steps", "2026-12-11T00:00:00Z", "2026-12-11T00:10:00Z", 1500.0))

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
        # 12-11 明细：有效时长 33′、5.50km(⚠+22%)、6′00″、148/166、144→164(+20)、效率 1.12、步频 155(-10)/108cm、↘22、前夜睡 7h15
        self.assertIn(
            "| 12-11 周五 08:00 | 33′ | 5.50km(⚠+22%) | 6′00″ | 148/166 | 144→164(+20) | 1.12 | 155(-10)/108cm | ↘22 | 7h15 |",
            text,
        )
        # 12-10 明细：有效时长 30′(+停5′)、4.50km(⚠+12%)、序列回退 HRR ↘15
        self.assertIn("| 12-10 周四 08:00 | 30′(+停5′) | 4.50km(⚠+12%) | 6′40″ | 155/160 |", text)
        self.assertIn("↘15", text)
        # 12-06 首次跑步标签
        self.assertIn("4.00km(首次)", text)
        # 四段心率结构输出（00:01=125 与 00:08=142 落 Q1 均 134）
        self.assertIn("四段心率 134→146→162→166", text)
        # 步行不进入跑步明细
        self.assertNotIn("1.50km", text)
        # VO2max 与训练笔录
        self.assertIn("VO2max 最新 41.5", text)
        self.assertIn("晨跑 4km（自述，未戴表）", text)

    def test_structured_training_log_merges_into_runs(self) -> None:
        build_db(self.db)
        self.log.write_text(
            "# 训练记录\n\n## 口述记录\n\n| 日期 | 类型 | 时长 | 距离 | RPE | 腿感 | 疼痛 | 跑姿焦点 | 备注 |\n"
            "|---|---|---|---|---|---|---|---|---|\n"
            "| 2026-12-11 | 跑步 | 33′ | 5.50km | 4 | 沉 | 0 | 步频 | 说整句有点吃力 |\n"
            "| 2026-12-13 | 力量 | 25′ | — | 6 | 酸 | 0 | — | 硬拉 60kg |\n"
            "\n## 旧记录\n\n- 2026-12-13 晨跑 4km（自述，未戴表）\n",
            encoding="utf-8",
        )
        text = running_view.render(4, UNTIL, self.db, self.ledger, self.log, now=NOW)
        # 12-11 那次跑的行尾并上了他的口述
        self.assertIn("| 12-11 周五 08:00 | 33′ | 5.50km(⚠+22%) | 6′00″ | 148/166 | 144→164(+20) | 1.12 | 155(-10)/108cm | ↘22 | 7h15 | RPE4·沉·痛0·焦点:步频（说整句有点吃力） |", text)
        # 12-13 的力量课没有手表跑步记录，单独列出；旧体散文行仍显示
        self.assertIn("口述但手表没有对应跑步记录", text)
        self.assertIn("- 2026-12-13：RPE6·酸·痛0（硬拉 60kg）", text)
        self.assertIn("晨跑 4km（自述，未戴表）", text)
        # 12-10 那次没口述，口述格为 —
        self.assertIn("| 12-10 周四 08:00 | 30′(+停5′) | 4.50km(⚠+12%) | 6′40″ | 155/160 |", text)
        self.assertIn("| ↘15 | — | — |", text)

    def test_30d_spike_thresholds_and_window(self) -> None:
        base_dt = datetime(2026, 12, 10, 8, 0, tzinfo=LOCAL)
        all_runs = [
            {"start_local": base_dt - timedelta(days=45), "distance_meters": 10000.0},  # 距 10 天前已 35 天，超 30 天窗不计
            {"start_local": base_dt - timedelta(days=10), "distance_meters": 5000.0},
            {"start_local": base_dt - timedelta(days=2), "distance_meters": 5400.0},    # +8% 不告警
            {"start_local": base_dt, "distance_meters": 6000.0},                        # 较 5.4km +11% 告警
            {"start_local": base_dt + timedelta(days=1), "distance_meters": 5000.0},    # <= 基准
        ]
        self.assertEqual("(首次)", running_view.compute_30d_spike_tag(all_runs[1], all_runs))
        self.assertEqual("(+8%)", running_view.compute_30d_spike_tag(all_runs[2], all_runs))
        self.assertEqual("(⚠+11%)", running_view.compute_30d_spike_tag(all_runs[3], all_runs))
        self.assertEqual("(≤基准)", running_view.compute_30d_spike_tag(all_runs[4], all_runs))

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
        self.assertIn("| 12-12 周六 08:00 | 30′ | — | — | — | — | — | — | ↘— | — |", text)

    def test_km_splits_and_native_running_dynamics(self) -> None:
        conn = sqlite3.connect(self.db)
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
        conn.execute(
            "INSERT INTO workouts(workout_type, start_time, end_time, duration_seconds, distance_meters) VALUES (?, ?, ?, ?, ?)",
            (37, "2026-12-12T00:00:00Z", "2026-12-12T00:12:00Z", 720.0, 2000.0),
        )
        samples = [
            # 第 1 km：360s（6′00″），每 60s 跑 166.6667m × 6
            *[
                (
                    "distance_walking_running",
                    f"2026-12-12T00:{i:02d}:00Z",
                    f"2026-12-12T00:{i + 1:02d}:00Z",
                    1000.0 / 6.0,
                )
                for i in range(6)
            ],
            # 第 2 km：360s（6′00″）
            *[
                (
                    "distance_walking_running",
                    f"2026-12-12T00:{i:02d}:00Z",
                    f"2026-12-12T00:{i + 1:02d}:00Z",
                    1000.0 / 6.0,
                )
                for i in range(6, 12)
            ],
            ("running_ground_contact_time", "2026-12-12T00:05:00Z", "2026-12-12T00:05:05Z", 264.0),
            ("running_vertical_oscillation", "2026-12-12T00:05:00Z", "2026-12-12T00:05:05Z", 8.6),
            ("running_stride_length", "2026-12-12T00:05:00Z", "2026-12-12T00:05:05Z", 104.2),
            ("running_power", "2026-12-12T00:05:00Z", "2026-12-12T00:05:05Z", 248.4),
            ("estimated_workout_effort_score", "2026-12-12T00:12:10Z", "2026-12-12T00:12:10Z", 6.5),
        ]
        conn.executemany(
            "INSERT INTO samples(type_code, start_time, end_time, value) VALUES (?, ?, ?, ?)",
            samples,
        )
        conn.commit()
        conn.close()
        text = running_view.render(2, UNTIL, self.db, self.ledger, self.log, now=NOW)
        self.assertIn("每公里 6′00″/6′00″", text)
        self.assertIn("动力学 触地264ms 振幅8.6cm 功率248W", text)
        self.assertIn("估RPE 6.5", text)
        self.assertIn("—/104cm", text)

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
