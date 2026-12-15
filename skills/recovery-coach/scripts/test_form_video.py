"""form_video.py 单测：用 ffmpeg 合成一段测试视频，验证抽帧、拼图、周期条与清单。"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import form_video as fv  # noqa: E402


def _make_video(path: Path, seconds: int = 2) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate=30",
         "-t", str(seconds), "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )


@unittest.skipIf(shutil.which("ffmpeg") is None, "本机没有 ffmpeg")
class FormVideoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.video = self.root / "clip.mp4"
        _make_video(self.video, seconds=2)

    def tearDown(self):
        self.tmp.cleanup()

    def test_probe(self):
        meta = fv.probe(self.video)
        self.assertEqual((meta["width"], meta["height"]), (320, 240))
        self.assertEqual(meta["fps"], 30.0)
        self.assertAlmostEqual(meta["duration"], 2.0, places=1)

    def test_extract_shapes_and_manifest(self):
        out = self.root / "out"
        m = fv.extract(self.video, out, start=0.0, duration=2.0, count=6, cycle_start=1.0, cycle_frames=8, cycle_step=0.05)
        self.assertEqual(len(m["frames"]), 6)
        self.assertEqual(len(m["frame_times_s"]), 6)
        self.assertAlmostEqual(m["frame_times_s"][0], 2.0 / 6 * 0.5, places=1)
        # 6 帧 → 2 张总览（4+2），第二张允许补白
        self.assertEqual(m["sheets"], ["sheet_01.jpg", "sheet_02.jpg"])
        for name in m["frames"] + m["sheets"] + m["cycle_frames"]:
            self.assertTrue((out / name).is_file(), name)
            self.assertGreater((out / name).stat().st_size, 1000, name)
        # 8 帧周期 → 两条 2×2 的周期条
        self.assertEqual(m["strips"], ["cycle_strip_01.jpg", "cycle_strip_02.jpg"])
        for name in m["strips"]:
            self.assertTrue((out / name).is_file(), name)
        self.assertEqual(m["cycle"]["frames"], 8)
        self.assertAlmostEqual(m["cycle"]["start"], 1.0, places=2)
        saved = json.loads((out / "frames.txt").read_text(encoding="utf-8"))
        self.assertEqual(saved["frames"], m["frames"])
        self.assertEqual(saved["meta"]["width"], 320)

    def test_clamps_and_defaults(self):
        out = self.root / "clamped"
        m = fv.extract(self.video, out, start=5.0, duration=10.0, count=2, cycle_frames=3, cycle_step=0.001)
        # start 超出时长被夹到结尾前 0.1s，duration 至少 0.1s；cycle_step 下限 0.01
        self.assertAlmostEqual(m["sampled"]["start"], 1.9, places=2)
        self.assertEqual(m["sampled"]["duration"], 0.1)
        self.assertEqual(m["cycle"]["step_s"], 0.01)
        self.assertEqual(len(m["frames"]), 2)

    def test_missing_video(self):
        with self.assertRaises(SystemExit):
            fv.extract(self.root / "nope.mp4", self.root / "x")


if __name__ == "__main__":
    unittest.main()
