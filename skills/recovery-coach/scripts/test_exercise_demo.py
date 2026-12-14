#!/usr/bin/env python3
"""exercise_demo.py 离线单元测试（不访问网络）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exercise_demo as ed


SAMPLE_ENTRIES = [
    {
        "id": 101,
        "name_en": "Plank",
        "name_zh": "",
        "category": "Abs",
        "muscles": ["Rectus abdominis"],
        "equipment": [],
        "description": "Hold a straight body line.",
        "videos": [{"url": "https://example.invalid/plank.mp4", "size": 5000000, "duration": "12.0", "author": "Goulart", "is_main": True}],
        "images": [{"url": "https://example.invalid/plank.png", "author": "philip", "is_main": True}],
    },
    {
        "id": 102,
        "name_en": "Single Arm Plank to Row",
        "name_zh": "",
        "category": "Abs",
        "muscles": ["Rectus abdominis"],
        "equipment": ["Dumbbell"],
        "description": "Advanced plank variation.",
        "videos": [],
        "images": [{"url": "https://example.invalid/plank-row.png", "author": "philip", "is_main": True}],
    },
    {
        "id": 103,
        "name_en": "Glute Bridge",
        "name_zh": "",
        "category": "Legs",
        "muscles": ["Gluteus maximus"],
        "equipment": [],
        "description": "Drive hips upward.",
        "videos": [],
        "images": [{"url": "https://example.invalid/bridge.jpg", "author": "alice", "is_main": True}],
    },
    {
        "id": 104,
        "name_en": "Text Only Squat",
        "name_zh": "",
        "category": "Legs",
        "muscles": ["Quadriceps"],
        "equipment": [],
        "description": "No media.",
        "videos": [],
        "images": [],
    },
]


class ExerciseDemoTests(unittest.TestCase):
    def test_strip_html(self) -> None:
        self.assertEqual(ed.strip_html("<p>Keep <b>back</b> flat &amp; steady.</p>"), "Keep back flat & steady.")

    def test_zh_alias_expansion_and_ranking(self) -> None:
        hits = ed.search_exercises(SAMPLE_ENTRIES, "平板支撑")
        self.assertEqual([h["id"] for h in hits], [101, 102])

    def test_media_only_filters_text_only(self) -> None:
        self.assertEqual(ed.search_exercises(SAMPLE_ENTRIES, "深蹲", media_only=True), [])
        hits_all = ed.search_exercises(SAMPLE_ENTRIES, "深蹲", media_only=False)
        self.assertEqual([h["id"] for h in hits_all], [104])

    def test_zh_glute_bridge_finds_image_entry(self) -> None:
        hits = ed.search_exercises(SAMPLE_ENTRIES, "臀桥")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], 103)

    def test_fetch_uses_local_cache_and_formats_media_tag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            media_dir = cache_dir / "media"
            media_dir.mkdir(parents=True)
            cached = media_dir / "wger-101.mp4"
            cached.write_bytes(b"0" * 2048)

            path, kind, author = ed.fetch_media(SAMPLE_ENTRIES[0], cache_dir, prefer="video")
            self.assertEqual(path, cached.resolve())
            self.assertEqual(kind, "video")
            self.assertEqual(author, "Goulart")

            out = ed.format_fetch_output(SAMPLE_ENTRIES[0], path, kind, author)
            self.assertIn(f"MEDIA:{cached.resolve()}", out)
            self.assertIn("CC-BY-SA 4.0", out)
            self.assertIn("Goulart", out)

    def test_load_index_reads_fresh_cache_without_network(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            (cache_dir / "wger-index.json").write_text(json.dumps(SAMPLE_ENTRIES), encoding="utf-8")
            loaded = ed.load_index(cache_dir, refresh=False)
            self.assertEqual(len(loaded), 4)


if __name__ == "__main__":
    unittest.main()
