#!/usr/bin/env python3
"""Scan the 点评 home-feed waterfall (杭州 channel) and list note cards with like counts.

Reads only (dumpLayout + swipe). Cards are grouped by column; a card = a ~518px-wide
Image followed by a title line, an author line and a like count.

  feedscan.py --steps 14 [--dist 1140]
"""
import argparse
import os
import sys
import time

sys.path.insert(0, "/Users/stringzhao/workspace/dpctl")
from dpctl.device import Device  # noqa: E402
from dpctl.uitree import walk, parse_bounds  # noqa: E402

SERIAL = os.environ.get("DP_SERIAL", "77TYD26826028730")
HDC = os.environ.get("DPCTL_HDC", "/Users/stringzhao/.local/harmony/command-line-tools/sdk/default/openharmony/toolchains/hdc")


def parse_likes(s):
    s = s.strip()
    try:
        if s.endswith("万"):
            return float(s[:-1]) * 10000
        return float(s)
    except ValueError:
        return -1.0


def cards(tree):
    imgs, texts = [], []
    for n in walk(tree):
        a = n.get("attributes", {}) or {}
        b = a.get("bounds")
        if not b:
            continue
        try:
            r = parse_bounds(b)
        except ValueError:
            continue
        w, h = r[2] - r[0], r[3] - r[1]
        t = (a.get("text") or "").strip()
        in_col = 330 < r[1] and r[3] < 2262
        if a.get("type") == "Image" and 480 <= w <= 560 and h >= 150 and in_col:
            imgs.append(r)
        elif t and in_col:
            texts.append((r, t))
    out = []
    for im in imgs:
        x1, y1, x2, y2 = im
        near = [(r, t) for r, t in texts if r[0] >= x1 - 40 and r[0] <= x2 and y2 - 30 <= r[1] <= y2 + 330]
        near.sort(key=lambda z: (z[0][1], z[0][0]))
        if not near:
            continue
        tr, title = near[0]
        if not (400 <= tr[2] - tr[0] <= 540):
            continue
        rest = [(r, t) for r, t in near[1:] if r[1] >= tr[3] - 10]
        author = next((t for r, t in rest if (r[3] - r[1]) <= 45 and parse_likes(t) < 0), "")
        likes = max([parse_likes(t) for r, t in rest if (r[3] - r[1]) <= 60 and (r[2] - r[0]) <= 90] + [-1.0])
        out.append({"col": "L" if x1 < 540 else "R", "img": im, "title": title.replace("\n", " "),
                    "title_rect": tr, "author": author, "likes": likes,
                    "ratio": round((y2 - y1) / (x2 - x1), 2)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=14)
    ap.add_argument("--dist", type=int, default=1140)
    ap.add_argument("--settle", type=float, default=1.6)
    a = ap.parse_args()
    dev = Device(serial=SERIAL, workdir="/tmp/dpctl-run/note")
    seen = {}
    for step in range(a.steps):
        tree = dev.dump()
        for c in cards(tree):
            if c["title"] not in seen:
                seen[c["title"]] = c
                print(f"[{step:02d}] {c['col']} ♥{c['likes']:>7.0f} {c['ratio']} @{c['author']} | {c['title'][:60]}")
        os.system(f'{HDC} -t {SERIAL} shell "uitest uiInput swipe 540 1900 540 {1900 - a.dist} 450" >/dev/null 2>&1')
        time.sleep(a.settle)
    print(f"-- {len(seen)} cards --")


if __name__ == "__main__":
    main()
