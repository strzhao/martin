#!/usr/bin/env python3
"""跑姿视频抽帧：把一段慢动作跑姿视频变成几张能交给 vision_analyze 看的图。

为什么要它：微信发来的视频落盘是 mp4，视觉模型只看图。这里不猜跑姿、不做姿态识别——
只负责把「一个触地周期」和「整段的均匀采样」切成清楚的帧，再让本机视觉模型按固定的观察
清单逐张描述（它只是眼睛，只说看到的），判断交给教练对照跑姿模块的评估表。
视觉服务配置从 hermes 配置的 auxiliary.vision 读，密钥只在内存里用。

用法：
  form_video.py --video <mp4> [--out <dir>] [--start 0] [--duration 6] [--count 8]
                [--cycle-start 1.0] [--cycle-frames 8] [--cycle-step 0.04]
                [--no-describe | --describe-all] [--prompt …] [--strip-prompt …]

产出（目录默认 ~/workspace/recovery-coach/form/<视频名>-<日期时间>/）：
  frame_NN.jpg          均匀采样的单帧（看整体：躯干、摆臂、骨盆），时刻见 frames.txt
  sheet_N.jpg           每 4 帧拼一张总览（左→右、上→下按时间顺序）
  cycle_NN.jpg          从 cycle-start 起每 cycle-step 秒一帧的连续帧（看一个触地周期）
  cycle_strip.jpg       连续帧拼成一条（8 帧一张，看落地瞬间到离地）
  frames.txt            以上清单 + 视频元信息 + 每帧时刻
  describe.txt          视觉模型对总览与周期条的逐张描述（--no-describe 时没有）
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

DEFAULT_OUT_ROOT = Path("~/workspace/recovery-coach/form")
SHEET_COLS, SHEET_ROWS = 2, 2  # 总览和周期条都用 2×2：视觉模型的延迟随图像 token 数涨，一条 8 帧又看不清脚
FRAME_WIDTH = 720
STRIP_FRAME_WIDTH = 480
OVERVIEW_DESCRIBE_COUNT = 3  # 默认只描述首/中/尾三帧，控制总耗时；--describe-all 才逐帧


def probe(video: Path) -> dict:
    """读视频元信息：宽、高、帧率、时长。"""
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate:format=duration",
            "-of", "json", str(video),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(f"ffprobe 读不了视频：{video.name}\n{result.stderr.strip()[:300]}")
    data = json.loads(result.stdout or "{}")
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    rate = str(stream.get("r_frame_rate", "0/1"))
    try:
        num, den = rate.split("/")
        fps = float(num) / float(den) if float(den) else 0.0
    except ValueError:
        fps = 0.0
    return {
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "fps": round(fps, 2),
        "duration": float(fmt.get("duration") or 0.0),
    }


def _ffmpeg(args: list[str]) -> None:
    result = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise SystemExit(f"ffmpeg 失败：{' '.join(args[:6])} …\n{result.stderr.strip()[:300]}")


def extract_frame(video: Path, ts: float, out: Path, width: int) -> None:
    # yuvj420p：ffmpeg 9 的 mjpeg 编码器要求全范围 YUV，否则报 non-standard 拒绝编码
    # 末尾的时刻可能落在最后一帧之后（元信息时长比画面略长），往前退几次再试
    for back in (0.0, 0.05, 0.1, 0.2, 0.4):
        attempt = max(0.0, ts - back)
        _ffmpeg(
            ["-ss", f"{attempt:.3f}", "-i", str(video), "-frames:v", "1", "-vf", f"scale={width}:-2",
             "-pix_fmt", "yuvj420p", "-q:v", "3", str(out)]
        )
        if out.is_file() and out.stat().st_size > 0:
            return
    raise SystemExit(f"第 {ts:.2f} 秒抽不到帧（视频可能比元信息标的短）：{out.name}")


def tile(pattern_dir: Path, pattern: str, start_number: int, cols: int, rows: int, out: Path) -> None:
    _ffmpeg(
        [
            "-framerate", "1", "-start_number", str(start_number), "-i", str(pattern_dir / pattern),
            "-frames:v", "1", "-vf", f"tile={cols}x{rows}:padding=6:margin=6:color=white",
            "-pix_fmt", "yuvj420p", "-q:v", "3", str(out),
        ]
    )


def extract(
    video: Path,
    out: Path,
    start: float | None = None,
    duration: float | None = None,
    count: int = 8,
    cycle_start: float | None = None,
    cycle_frames: int = 8,
    cycle_step: float = 0.04,
) -> dict:
    video = video.expanduser()
    if not video.is_file():
        raise SystemExit(f"找不到视频：{video}")
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise SystemExit("本机没有 ffmpeg/ffprobe，抽不了帧。")
    meta = probe(video)
    total = meta["duration"]
    if total <= 0:
        raise SystemExit("视频时长读出来是 0，文件可能坏了或不是视频。")

    min_tail = 0.1  # 起点最多顶到结尾前 0.1 秒，保证至少抽得到帧
    start = 0.0 if start is None else max(0.0, min(start, total - min_tail))
    if duration is None:
        duration = total - start
    duration = max(min_tail, min(duration, total - start))
    count = max(1, count)

    out = out.expanduser()
    out.mkdir(parents=True, exist_ok=True)

    # 1) 整段均匀采样：每段的中间时刻，避开首尾黑帧/对焦
    interval = duration / count
    frames: list[str] = []
    frame_times: list[float] = []
    for i in range(count):
        ts = min(start + interval * (i + 0.5), total - 0.02)
        name = f"frame_{i + 1:02d}.jpg"
        extract_frame(video, ts, out / name, FRAME_WIDTH)
        frames.append(name)
        frame_times.append(round(ts, 2))

    # 2) 每 4 帧一张总览
    per_sheet = SHEET_COLS * SHEET_ROWS
    sheets: list[str] = []
    for s in range(0, count, per_sheet):
        name = f"sheet_{s // per_sheet + 1:02d}.jpg"
        tile(out, "frame_%02d.jpg", s + 1, SHEET_COLS, SHEET_ROWS, out / name)
        sheets.append(name)

    # 3) 一个触地周期的连续帧 + 拼条
    if cycle_start is None:
        cycle_start = start + duration / 2
    cycle_start = max(0.0, min(cycle_start, total - cycle_step * max(1, min(cycle_frames, 2))))
    cycle_frames = max(1, cycle_frames)
    cycle_step = max(0.01, cycle_step)
    _ffmpeg(
        [
            "-ss", f"{cycle_start:.3f}", "-i", str(video),
            "-vf", f"fps=1/{cycle_step},scale={STRIP_FRAME_WIDTH}:-2", "-frames:v", str(cycle_frames),
            "-pix_fmt", "yuvj420p", "-q:v", "3", str(out / "cycle_%02d.jpg"),
        ]
    )
    cycles = sorted(p.name for p in out.glob("cycle_[0-9][0-9].jpg"))
    # 周期帧按 4 帧一条拼成 2×2：视觉模型的延迟随图像 token 数涨，4×2 一条又看不清脚
    strips: list[str] = []
    per_strip = SHEET_COLS * SHEET_ROWS
    for s in range(0, len(cycles), per_strip):
        name = f"cycle_strip_{s // per_strip + 1:02d}.jpg"
        tile(out, "cycle_%02d.jpg", s + 1, SHEET_COLS, SHEET_ROWS, out / name)
        strips.append(name)

    manifest = {
        "video": str(video),
        "meta": meta,
        "sampled": {"start": round(start, 2), "duration": round(duration, 2), "count": count},
        "cycle": {"start": round(cycle_start, 2), "frames": len(cycles), "step_s": cycle_step},
        "frames": frames,
        "frame_times_s": frame_times,
        "sheets": sheets,
        "cycle_frames": cycles,
        "strips": strips,
        "out": str(out),
    }
    (out / "frames.txt").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


DEFAULT_HERMES_CONFIG = Path("~/.hermes/config.yaml")
VISION_TIMEOUT_S = 240
VISION_MAX_TOKENS = 400

# 给本机视觉模型的观察清单：只问看得见的，不要它下结论。教练拿这些描述对照跑姿模块的评估表。
OVERVIEW_PROMPT = (
    "这是一帧手机拍摄的跑步视频截图。你只负责描述看到的，不推测、不给建议、不评价好坏。逐项回答，每项一两句：\n"
    "1. 拍摄角度：是侧面（人左右方向跑过镜头）、后面，还是斜前方？人物在画面里够大吗，有没有运动模糊、遮挡、逆光？\n"
    "2. 躯干：是整体略向前倾（耳-肩-髋大致一条斜线），还是弯腰驼背、或明显后仰？\n"
    "3. 手臂：是否前后摆动？有没有手越过身体中线、肩膀耸起、手臂横向甩？\n"
    "4. 头和视线：平视前方、低头还是抬头？\n"
    "5. 这一帧脚的状态：有没有脚正在接触地面？如果有，是脚掌哪个部位接触、落地点在髋部正下方还是明显在身体前方、落地腿的膝盖是微屈还是伸直、膝盖以下的小腿是否向前伸出？如果这帧不在落地瞬间，就写「这帧不在落地瞬间」。\n"
    "每项一行、总共不超过 150 字。看不清的项直接写「看不清」。"
)
STRIP_PROMPT = (
    "这 4 帧是同一次跑步里一只脚从落地前到离地的连续瞬间（左上→右上→左下→右下按时间顺序，间隔很短）。你只负责描述看到的，不推测、不给建议。逐项回答：\n"
    "1. 哪一帧（左上/右上/左下/右下）是脚刚接触地面的瞬间？如果 4 帧里都没有，就说没有。\n"
    "2. 那一帧：脚掌哪个部位先着地——脚跟、整个脚掌、还是前掌/脚尖？落地点在髋部正下方，还是在身体前方多远（按腿长粗估）？\n"
    "3. 那一帧：膝盖以下的小腿是否向前伸出（胫骨从膝盖向脚跟往前斜）？膝盖是伸直还是弯曲？\n"
    "4. 落地后到离地：脚在身体下方滚动的过程清楚吗？离地时腿是自然向后还是刻意蹬伸？\n"
    "5. 骨盆高度在这 4 帧里是否明显上下起伏？\n"
    "每项一行、总共不超过 150 字。看不清的项直接写「看不清」。"
)


def load_vision_config(config_path: Path) -> dict | None:
    """从 hermes 配置里读 auxiliary.vision（base_url / model / api_key），密钥只在内存里用，不打印。"""
    path = config_path.expanduser()
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    match = re.search(r"\n  vision:\n((?:    .*\n)+)", text)
    if not match:
        return None
    block = match.group(1)

    def _field(name: str, default: str = "") -> str:
        found = re.search(rf"\n    {name}:\s*(.*)", f"\n{block}")
        return found.group(1).strip().strip("\"'") if found else default

    base_url = _field("base_url")
    model = _field("model")
    if not base_url or not model:
        return None
    return {"base_url": base_url.rstrip("/"), "model": model, "api_key": _field("api_key")}


def describe_image(image: Path, prompt: str, vision: dict) -> str:
    """把一张图和观察问题交给本机视觉模型，返回文字描述。失败时返回一句说明，不抛异常。"""
    data_url = "data:image/jpeg;base64," + base64.b64encode(image.read_bytes()).decode()
    body = {
        "model": vision["model"],
        "max_tokens": VISION_MAX_TOKENS,
        "temperature": 0.1,
        # 本机 Qwen 系列默认会先输出一段思考再回答，关掉能把 90 秒压到 20 秒；服务端不认识这个字段会忽略
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]}],
    }
    headers = {"Content-Type": "application/json"}
    if vision.get("api_key"):
        headers["Authorization"] = f"Bearer {vision['api_key']}"
    request = urllib.request.Request(f"{vision['base_url']}/chat/completions", data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=VISION_TIMEOUT_S) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        return f"[视觉服务拒绝：HTTP {exc.code}，{exc.read()[:160].decode(errors='replace')}]"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return f"[视觉服务没应答（{type(exc).__name__}）：图在 {image.name}，可把它交给 vision_analyze 再试]"
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return "[视觉服务返回了空内容]"
    return (content or "").strip() or "[视觉服务返回了空内容]"


def default_out(video: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return DEFAULT_OUT_ROOT.expanduser() / f"{video.stem}-{stamp}"


def main() -> int:
    parser = argparse.ArgumentParser(description="跑姿视频抽帧：整段均匀采样 + 一个触地周期的连续帧，产出自带清单的图片目录")
    parser.add_argument("--video", type=Path, required=True, help="mp4/mov 路径（微信落盘的 video.mp4 也可以）")
    parser.add_argument("--out", type=Path, default=None, help="输出目录（默认 ~/workspace/recovery-coach/form/<视频名>-<时间>/）")
    parser.add_argument("--start", type=float, default=None, help="从第几秒开始（默认 0）")
    parser.add_argument("--duration", type=float, default=None, help="取多长（默认到结尾）")
    parser.add_argument("--count", type=int, default=8, help="整段均匀采几帧（默认 8）")
    parser.add_argument("--cycle-start", type=float, default=None, help="触地周期从第几秒起（默认取段中间）")
    parser.add_argument("--cycle-frames", type=int, default=8, help="周期取几帧（默认 8）")
    parser.add_argument("--cycle-step", type=float, default=0.04, help="周期帧间隔秒（默认 0.04，约 25 帧/秒）")
    parser.add_argument("--no-describe", action="store_true", help="只抽帧，不叫视觉模型描述（默认会描述总览和周期条）")
    parser.add_argument("--describe-all", action="store_true", help="连单帧也逐张描述（慢，看不清时才用）")
    parser.add_argument("--prompt", default=None, help="替换总览图的观察问题（默认用内置的跑姿观察清单）")
    parser.add_argument("--strip-prompt", default=None, help="替换触地周期条的观察问题")
    parser.add_argument("--hermes-config", type=Path, default=DEFAULT_HERMES_CONFIG, help="从哪读视觉服务配置（auxiliary.vision）")
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    out = args.out or default_out(args.video)
    m = extract(args.video, out, args.start, args.duration, args.count, args.cycle_start, args.cycle_frames, args.cycle_step)

    meta = m["meta"]
    print(
        f"视频 {meta['width']}x{meta['height']}，{meta['fps']} 帧/秒，{meta['duration']:.1f} 秒；"
        f"采样 {m['sampled']['start']}s 起 {m['sampled']['duration']}s 共 {m['sampled']['count']} 帧；"
        f"触地周期 {m['cycle']['start']}s 起每 {m['cycle']['step_s']}s 一帧共 {m['cycle']['frames']} 帧。"
    )
    print(f"输出目录：{m['out']}")
    print("整段总览（看躯干、摆臂、骨盆、整体是否舒展）：" + " ".join(m["sheets"]))
    print("各帧时刻（秒）：" + " ".join(f"{n.split('_')[1].split('.')[0]}@{t}" for n, t in zip(m["frames"], m["frame_times_s"])))
    print("触地周期条（每条 4 帧，看落地点相对身体、小腿是否前伸、落地轻重）：" + (" ".join(m["strips"]) or "无"))
    print("单帧（总览看不清时逐张看）：" + " ".join(m["frames"]))

    if not args.no_describe:
        vision = load_vision_config(args.hermes_config)
        if vision is None:
            print("\n没找到本机视觉服务配置（hermes 配置里没有 auxiliary.vision），跳过描述；可把图逐张交给 vision_analyze。")
        else:
            overview_prompt = args.prompt or OVERVIEW_PROMPT
            strip_prompt = args.strip_prompt or STRIP_PROMPT
            # 延迟随图像 token 数涨（一帧约 20 秒、一张 2×2 拼图约 40–80 秒）：默认首/中/尾三帧 + 周期条
            frames = m["frames"]
            if args.describe_all or len(frames) <= OVERVIEW_DESCRIBE_COUNT:
                picked = frames
            else:
                last = len(frames) - 1
                picked = sorted({frames[0], frames[last // 2], frames[last]}, key=frames.index)
            jobs: list[tuple[str, str]] = [(name, overview_prompt) for name in picked]
            jobs.extend((name, strip_prompt) for name in m["strips"])
            print("\n以下是本机视觉模型对这些图的逐张描述（它只是眼睛：只说看到的，判断是你的事；「看不清」就是看不清，别脑补）：")
            saved: list[str] = []
            for name, prompt in jobs:
                text = describe_image(out / name, prompt, vision)
                print(f"\n【{name}】\n{text}")
                saved.append(f"【{name}】\n{text}")
            (out / "describe.txt").write_text("\n\n".join(saved) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
