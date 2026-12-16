"""training_log.py 单测：模板建文件、追加到表尾、重复行去重、解析、按日合并。"""

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import training_log as tl  # noqa: E402


class TrainingLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "training-log.md"

    def tearDown(self):
        self.tmp.cleanup()

    def test_creates_template_and_appends_in_order(self):
        first = tl.add_row(self.log, {"date": "2026-12-15", "type": "跑步", "rpe": "3", "legs": "轻松", "pain": "0", "focus": "步频"})
        second = tl.add_row(self.log, {"date": "2026-12-16", "type": "力量", "note": "硬拉 60kg"})
        text = self.log.read_text(encoding="utf-8")
        self.assertIn(tl.TABLE_HEADER, text)
        self.assertIn(first, text)
        self.assertIn(second, text)
        self.assertLess(text.index(first), text.index(second))
        rows = tl.parse_rows(text)
        self.assertEqual([r["date"] for r in rows], ["2026-12-15", "2026-12-16"])
        self.assertEqual(rows[0]["focus"], "步频")
        self.assertEqual(rows[1]["note"], "硬拉 60kg")

    def test_appends_to_existing_table_below_legacy_lines(self):
        self.log.write_text(
            "# 训练记录\n\n## 口述记录\n\n" + tl.TABLE_HEADER + "\n" + tl.TABLE_SEPARATOR + "\n"
            "| 2026-12-14 | 跑步 | — | 4.00km | — | — | — | — | 自述，表未同步 |\n\n"
            "## 旧记录\n\n- 2026-12-13 晨跑 4km\n",
            encoding="utf-8",
        )
        line = tl.add_row(self.log, {"date": "2026-12-15", "type": "跑步", "rpe": "2"})
        text = self.log.read_text(encoding="utf-8")
        rows = tl.parse_rows(text)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["rpe"], "2")
        # 新行插在表内，而不是追加到散文后面
        self.assertLess(text.index(line), text.index("## 旧记录"))
        self.assertEqual(tl.legacy_lines(text), ["- 2026-12-13 晨跑 4km"])

    def test_duplicate_line_not_written_twice(self):
        row = {"date": "2026-12-15", "type": "跑步", "rpe": "3"}
        tl.add_row(self.log, row)
        tl.add_row(self.log, row)
        self.assertEqual(len(tl.parse_rows(self.log.read_text(encoding="utf-8"))), 1)

    def test_table_added_when_file_has_no_table(self):
        self.log.write_text("# 训练记录\n\n- 2026-12-13 晨跑 4km\n", encoding="utf-8")
        tl.add_row(self.log, {"date": "2026-12-15", "type": "跑步"})
        text = self.log.read_text(encoding="utf-8")
        self.assertIn("## 口述记录", text)
        self.assertEqual(len(tl.parse_rows(text)), 1)
        self.assertEqual(tl.legacy_lines(text), ["- 2026-12-13 晨跑 4km"])

    def test_compact_and_rows_for_day(self):
        rows = [
            {"date": "2026-12-15", "rpe": "3", "legs": "轻松", "pain": "0", "focus": "步频"},
            {"date": "2026-12-15", "type": "力量", "rpe": "5", "legs": ""},
            {"date": "2026-12-14", "rpe": "", "legs": "", "pain": "", "focus": ""},
        ]
        picked = tl.rows_for_day(rows, date(2026, 12, 15))
        self.assertEqual(len(picked), 2)
        self.assertEqual(tl.compact(picked[0]), "RPE3·轻松·痛0·焦点:步频")
        self.assertEqual(tl.compact(rows[2]), "")

    def test_empty_cells_render_as_dash(self):
        line = tl.format_row({"date": "2026-12-15", "type": "跑步", "rpe": "3"})
        self.assertEqual(line.count("|"), 10)
        self.assertIn("| 跑步 | — | — | 3 |", line)


if __name__ == "__main__":
    unittest.main()
