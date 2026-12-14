#!/usr/bin/env python3
"""搜索并拉取开放动作库（wger，CC-BY-SA）的示范视频或图片，供微信 MEDIA: 直接发送。

用法：
    python3 exercise_demo.py --search "深蹲"
    python3 exercise_demo.py --search "glute bridge" --limit 5
    python3 exercise_demo.py --fetch 256
    python3 exercise_demo.py --fetch 256 --prefer image

缓存目录默认 ~/.hermes/cache/recovery-coach/（受 hermes MEDIA: 白名单信任）。
只用 Python 标准库；视频压缩与 webp 转 jpg 用本机 ffmpeg（无则回退原文件）。
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

WGER_EXERCISEINFO_URL = "https://wger.de/api/v2/exerciseinfo/?limit=200"
DEFAULT_CACHE_DIR = Path("~/.hermes/cache/recovery-coach")
INDEX_TTL_SECONDS = 7 * 24 * 3600
CLASH_PROXY_HOST = "127.0.0.1"
CLASH_PROXY_PORT = 7890
MAX_VIDEO_BYTES_FOR_RAW = 10 * 1024 * 1024  # 10 MB

# 常见中文健身/跑步力量动作 → 英文检索词，避免搜中文时 wger 翻译稀疏导致零命中
ZH_ALIASES: dict[str, list[str]] = {
    "深蹲": ["squat"],
    "高脚杯深蹲": ["goblet squat", "squat"],
    "保加利亚分腿蹲": ["bulgarian split squat", "split squat", "lunge"],
    "分腿蹲": ["split squat", "lunge"],
    "箭步蹲": ["lunge"],
    "弓步": ["lunge"],
    "弓步蹲": ["lunge"],
    "臀桥": ["glute bridge", "hip thrust", "bridge"],
    "单腿臀桥": ["glute bridge", "bridge"],
    "臀推": ["hip thrust", "glute bridge"],
    "硬拉": ["deadlift"],
    "罗马尼亚硬拉": ["romanian deadlift", "deadlift"],
    "单腿硬拉": ["single leg deadlift", "romanian deadlift", "deadlift"],
    "提踵": ["calf raise"],
    "站姿提踵": ["standing calf raise", "calf raise"],
    "坐姿提踵": ["sitting calf raise", "calf raise"],
    "俯卧撑": ["push up", "pushup"],
    "平板支撑": ["plank"],
    "侧平板": ["side plank", "plank"],
    "死虫": ["dead bug", "crunch"],
    "鸟狗": ["bird dog", "superman"],
    "超人": ["superman"],
    "划船": ["row"],
    "哑铃划船": ["dumbbell row", "bent over row"],
    "高位下拉": ["lat pull down", "pulldown"],
    "引体向上": ["pull up", "pullup"],
    "肩推": ["shoulder press", "overhead press"],
    "推举": ["press"],
    "前平举": ["front raise"],
    "侧平举": ["lateral raise"],
    "卧推": ["bench press"],
    "靠墙静蹲": ["wall sit", "squat"],
    "蛤壳": ["clamshell", "hip abduction"],
    "卷腹": ["crunch"],
    "农夫行走": ["farmer walk", "carry"],
    "壶铃摇摆": ["kettlebell swing"],
    "面拉": ["face pull"],
    "弹力带外旋": ["external rotation", "rotator"],
    "拉伸": ["stretch"],
    "核心": ["plank", "crunch"],
}

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(text: str) -> str:
    cleaned = _TAG_RE.sub(" ", text or "")
    cleaned = html.unescape(cleaned)
    return _WS_RE.sub(" ", cleaned).strip()


def detect_proxy() -> str | None:
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        val = os.environ.get(key, "").strip()
        if val:
            return val
    try:
        with socket.create_connection((CLASH_PROXY_HOST, CLASH_PROXY_PORT), timeout=0.3):
            return f"http://{CLASH_PROXY_HOST}:{CLASH_PROXY_PORT}"
    except OSError:
        return None


def http_get_bytes(url: str, *, timeout: int = 30, use_proxy: bool = True) -> bytes:
    headers = {"User-Agent": "recovery-coach-exercise-demo/1.0"}
    proxy = detect_proxy() if use_proxy else None
    openers: list[urllib.request.OpenerDirector] = []
    if proxy:
        openers.append(urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy})))
    openers.append(urllib.request.build_opener(urllib.request.ProxyHandler({})))

    last_err: Exception | None = None
    for opener in openers:
        req = urllib.request.Request(url, headers=headers)
        try:
            with opener.open(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:
            last_err = exc
    assert last_err is not None
    raise last_err


def distill_exercise(raw: dict[str, Any]) -> dict[str, Any]:
    translations = raw.get("translations") or []
    en = next((t for t in translations if t.get("language") == 2 and (t.get("name") or "").strip()), None)
    zh = next((t for t in translations if t.get("language") == 24 and (t.get("name") or "").strip()), None)
    fallback = next((t for t in translations if (t.get("name") or "").strip()), {})
    primary = en or fallback

    muscles = [m.get("name_en") or m.get("name") or "" for m in (raw.get("muscles") or [])]
    muscles = [m for m in muscles if m]
    equipment = [eq.get("name") or "" for eq in (raw.get("equipment") or []) if eq.get("name")]
    category = (raw.get("category") or {}).get("name") or ""

    videos = [
        {
            "url": v.get("video") or "",
            "size": int(v.get("size") or 0),
            "duration": str(v.get("duration") or ""),
            "author": (v.get("license_author") or "wger contributors").strip(),
            "is_main": bool(v.get("is_main")),
        }
        for v in (raw.get("videos") or [])
        if v.get("video")
    ]
    videos.sort(key=lambda item: (not item["is_main"], item["size"] or 10**9))

    images = [
        {
            "url": img.get("image") or "",
            "author": (img.get("license_author") or "wger contributors").strip(),
            "is_main": bool(img.get("is_main")),
        }
        for img in (raw.get("images") or [])
        if img.get("image")
    ]
    images.sort(key=lambda item: (not item["is_main"],))

    return {
        "id": int(raw["id"]),
        "name_en": (primary.get("name") or "").strip(),
        "name_zh": (zh.get("name") or "").strip() if zh else "",
        "category": category,
        "muscles": muscles,
        "equipment": equipment,
        "description": strip_html(primary.get("description") or "")[:400],
        "videos": videos,
        "images": images,
    }


def load_index(cache_dir: Path, *, refresh: bool = False) -> list[dict[str, Any]]:
    cache_dir = cache_dir.expanduser()
    index_path = cache_dir / "wger-index.json"
    if not refresh and index_path.is_file():
        age = time.time() - index_path.stat().st_mtime
        if age < INDEX_TTL_SECONDS:
            try:
                data = json.loads(index_path.read_text(encoding="utf-8"))
                if isinstance(data, list) and data:
                    return data
            except (OSError, ValueError):
                pass

    entries: list[dict[str, Any]] = []
    url: str | None = WGER_EXERCISEINFO_URL
    while url:
        payload = json.loads(http_get_bytes(url, timeout=30).decode("utf-8"))
        for raw in payload.get("results") or []:
            if "id" in raw:
                entries.append(distill_exercise(raw))
        url = payload.get("next")

    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = index_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, index_path)
    return entries


def expand_query(query: str) -> list[str]:
    q = query.strip()
    if not q:
        return []
    candidates = [q]
    if q in ZH_ALIASES:
        candidates.extend(ZH_ALIASES[q])
    else:
        for zh_key, en_list in ZH_ALIASES.items():
            if zh_key in q:
                candidates.extend(en_list)
    # 去重保序
    seen: set[str] = set()
    out: list[str] = []
    for item in candidates:
        low = item.lower().strip()
        if low and low not in seen:
            seen.add(low)
            out.append(low)
    return out


def score_exercise(entry: dict[str, Any], queries: list[str]) -> tuple[int, int, int, int] | None:
    name_en = (entry.get("name_en") or "").lower()
    name_zh = (entry.get("name_zh") or "").lower()
    haystack = " ".join([name_en, name_zh, (entry.get("category") or "").lower(), " ".join(entry.get("muscles") or []).lower()])
    best_match = 0
    for q in queries:
        if q == name_en or (name_zh and q == name_zh):
            best_match = max(best_match, 4)
        elif q in name_en or (name_zh and q in name_zh):
            best_match = max(best_match, 3)
        else:
            tokens = [tok for tok in re.split(r"[\s\-_/]+", q) if tok]
            if tokens and all(tok in name_en or (name_zh and tok in name_zh) for tok in tokens):
                best_match = max(best_match, 2)
            elif tokens and all(tok in haystack for tok in tokens):
                best_match = max(best_match, 1)
    if best_match == 0:
        return None
    has_video = 1 if entry.get("videos") else 0
    has_image = 1 if entry.get("images") else 0
    # 名称越短通常越是基础标准动作（如 "Plank" 排在 "Single Arm Plank to Row" 前面）
    return (best_match, has_video, has_image, -len(name_en))


def search_exercises(entries: list[dict[str, Any]], query: str, *, limit: int = 8, media_only: bool = True) -> list[dict[str, Any]]:
    queries = expand_query(query)
    if not queries:
        return []
    scored: list[tuple[tuple[int, int, int, int], dict[str, Any]]] = []
    for entry in entries:
        if media_only and not (entry.get("videos") or entry.get("images")):
            continue
        score = score_exercise(entry, queries)
        if score is not None:
            scored.append((score, entry))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [entry for _, entry in scored[:limit]]


def _ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def _transcode_video(src: Path, dst: Path) -> bool:
    ffmpeg = _ffmpeg_path()
    if not ffmpeg:
        return False
    tmp_dst = dst.with_suffix(".tmp.mp4")
    cmd = [
        ffmpeg, "-y", "-loglevel", "error",
        "-i", str(src),
        "-vf", "scale='min(720,iw)':-2",
        "-c:v", "libx264", "-profile:v", "main", "-pix_fmt", "yuv420p",
        "-crf", "28", "-an", "-movflags", "+faststart",
        str(tmp_dst),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=120)
        if tmp_dst.is_file() and tmp_dst.stat().st_size > 0:
            os.replace(tmp_dst, dst)
            return True
    except (subprocess.SubprocessError, OSError):
        pass
    finally:
        if tmp_dst.exists():
            tmp_dst.unlink(missing_ok=True)
    return False


def _convert_image_to_jpg(src: Path, dst: Path) -> bool:
    ffmpeg = _ffmpeg_path()
    if not ffmpeg:
        return False
    tmp_dst = dst.with_suffix(".tmp.jpg")
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(src), "-q:v", "3", str(tmp_dst)]
    try:
        subprocess.run(cmd, check=True, timeout=30)
        if tmp_dst.is_file() and tmp_dst.stat().st_size > 0:
            os.replace(tmp_dst, dst)
            return True
    except (subprocess.SubprocessError, OSError):
        pass
    finally:
        if tmp_dst.exists():
            tmp_dst.unlink(missing_ok=True)
    return False


def fetch_media(entry: dict[str, Any], cache_dir: Path, *, prefer: str = "video") -> tuple[Path | None, str, str]:
    """拉取并缓存本地示范素材，返回 (本地绝对路径或 None, 类型 video/image/none, 作者署名)。"""
    media_dir = cache_dir.expanduser() / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    ex_id = entry["id"]

    videos = entry.get("videos") or []
    images = entry.get("images") or []
    order = ("video", "image") if prefer == "video" else ("image", "video")

    for kind in order:
        if kind == "video" and videos:
            vid = videos[0]
            dst = media_dir / f"wger-{ex_id}.mp4"
            if dst.is_file() and dst.stat().st_size > 0:
                return dst.resolve(), "video", vid.get("author") or "wger contributors"
            data = http_get_bytes(vid["url"], timeout=90)
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
                tmp.write(data)
                raw_path = Path(tmp.name)
            try:
                if _transcode_video(raw_path, dst):
                    return dst.resolve(), "video", vid.get("author") or "wger contributors"
                if raw_path.stat().st_size <= MAX_VIDEO_BYTES_FOR_RAW:
                    shutil.copyfile(raw_path, dst)
                    return dst.resolve(), "video", vid.get("author") or "wger contributors"
            finally:
                raw_path.unlink(missing_ok=True)

        if kind == "image" and images:
            img = images[0]
            url_path = img["url"].split("?", 1)[0]
            ext = Path(url_path).suffix.lower() or ".png"
            target_ext = ".jpg" if ext == ".webp" else ext
            dst = media_dir / f"wger-{ex_id}{target_ext}"
            if dst.is_file() and dst.stat().st_size > 0:
                return dst.resolve(), "image", img.get("author") or "wger contributors"
            data = http_get_bytes(img["url"], timeout=45)
            if ext == ".webp":
                with tempfile.NamedTemporaryFile(suffix=".webp", delete=False) as tmp:
                    tmp.write(data)
                    raw_path = Path(tmp.name)
                try:
                    if _convert_image_to_jpg(raw_path, dst):
                        return dst.resolve(), "image", img.get("author") or "wger contributors"
                finally:
                    raw_path.unlink(missing_ok=True)
            tmp_dst = dst.with_suffix(dst.suffix + ".tmp")
            tmp_dst.write_bytes(data)
            os.replace(tmp_dst, dst)
            return dst.resolve(), "image", img.get("author") or "wger contributors"

    return None, "none", ""


def format_search_results(results: list[dict[str, Any]], query: str) -> str:
    if not results:
        return f"没有找到带示范素材的动作（关键词：{query}）。可换英文关键词或加 --all 搜纯文字条目。"
    lines = [f"找到 {len(results)} 个匹配动作（关键词：{query}）："]
    for entry in results:
        tags: list[str] = []
        if entry.get("videos"):
            dur = entry["videos"][0].get("duration") or ""
            tags.append(f"视频 {dur}s" if dur else "视频")
        if entry.get("images"):
            tags.append("图示")
        media_tag = "/".join(tags) if tags else "无图"
        zh = f"（{entry['name_zh']}）" if entry.get("name_zh") else ""
        muscles = "、".join(entry.get("muscles") or []) or entry.get("category") or "—"
        lines.append(f"- id={entry['id']} | {entry['name_en']}{zh} | [{media_tag}] | {muscles}")
    lines.append("拉取到本地并生成微信 MEDIA: 路径：加 --fetch <id>")
    return "\n".join(lines)


def format_fetch_output(entry: dict[str, Any], media_path: Path | None, kind: str, author: str) -> str:
    zh = f"（{entry['name_zh']}）" if entry.get("name_zh") else ""
    lines = [f"动作：{entry['name_en']}{zh} (wger id={entry['id']})"]
    if entry.get("muscles"):
        lines.append("目标肌群：" + "、".join(entry["muscles"]))
    if entry.get("equipment"):
        lines.append("器械：" + "、".join(entry["equipment"]))
    if entry.get("description"):
        lines.append("英文说明：" + entry["description"])
    if media_path is not None:
        size_kb = round(media_path.stat().st_size / 1024)
        lines.append(f"素材类型：{kind}（{size_kb} KB）")
        lines.append(f"MEDIA:{media_path}")
        lines.append(f"署名：示范素材来自 wger（作者 {author}，CC-BY-SA 4.0）")
    else:
        lines.append("该动作在 wger 暂无可用视频或图片。")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="从 wger 动作库搜索/拉取示范视频与图片")
    parser.add_argument("--search", help="按中英文关键词搜索动作")
    parser.add_argument("--fetch", type=int, help="按 wger 动作 id 下载并缓存示范素材")
    parser.add_argument("--prefer", choices=("video", "image"), default="video", help="优先拉视频还是图片（默认 video）")
    parser.add_argument("--limit", type=int, default=8, help="搜索返回条数上限（默认 8）")
    parser.add_argument("--all", action="store_true", help="搜索时包含没有图片/视频的纯文字动作")
    parser.add_argument("--refresh", action="store_true", help="强制刷新本地 wger 索引缓存")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR, help="缓存目录")
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    if not args.search and args.fetch is None:
        parser.error("请指定 --search <关键词> 或 --fetch <id>")

    entries = load_index(args.cache_dir, refresh=args.refresh)
    if args.search:
        hits = search_exercises(entries, args.search, limit=max(args.limit, 1), media_only=not args.all)
        print(format_search_results(hits, args.search))
        return 0

    target = next((e for e in entries if e["id"] == args.fetch), None)
    if target is None:
        print(f"未找到 wger 动作 id={args.fetch}", file=sys.stderr)
        return 1
    media_path, kind, author = fetch_media(target, args.cache_dir, prefer=args.prefer)
    print(format_fetch_output(target, media_path, kind, author))
    return 0


if __name__ == "__main__":
    sys.exit(main())
