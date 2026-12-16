#!/usr/bin/env python3
"""Open chosen feed cards by title, capture the note detail (texts + screenshots), go back.

Read-only: taps note titles, swipes, presses Back. Never taps 关注/赞/收藏/评论.

  samplegrab.py --targets t1.txt t2.txt ... [--out DIR]
Each target is a substring of the card title. Scans upward (towards the feed top)
until every target is captured or --max-steps is exhausted.
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, "/Users/stringzhao/workspace/dpctl")
from dpctl.device import Device  # noqa: E402
from dpctl.uitree import walk, parse_bounds, center  # noqa: E402

SERIAL = os.environ.get("DP_SERIAL", "77TYD26826028730")
HDC = os.environ.get("DPCTL_HDC", "/Users/stringzhao/.local/harmony/command-line-tools/sdk/default/openharmony/toolchains/hdc")


def shell(cmd):
    os.system(f'{HDC} -t {SERIAL} shell "{cmd}" >/dev/null 2>&1')


def text_nodes(tree):
    out, seen = [], set()
    for n in walk(tree):
        a = n.get("attributes", {}) or {}
        b = a.get("bounds")
        t = (a.get("text") or "").strip()
        if not b or not t:
            continue
        try:
            r = parse_bounds(b)
        except ValueError:
            continue
        if (t, r) in seen:
            continue
        seen.add((t, r))
        out.append({"text": t, "rect": r, "c": center(r), "type": a.get("type", ""),
                    "clk": a.get("clickable") in (True, "true", "True")})
    return out


def find_title(nodes, sub):
    """A card title: 400-540px wide text box containing the substring, below the header."""
    for n in nodes:
        w = n["rect"][2] - n["rect"][0]
        if sub in n["text"] and 400 <= w <= 540 and n["rect"][1] > 330:
            return n
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--targets", nargs="+", required=True)
    ap.add_argument("--out", default="/Users/stringzhao/workspace/martin/skills/dianping-note/research/samples")
    ap.add_argument("--max-steps", type=int, default=30)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    dev = Device(serial=SERIAL, workdir="/tmp/dpctl-run/note")
    todo = list(a.targets)
    idx = 0
    for step in range(a.max_steps):
        if not todo:
            break
        nodes = text_nodes(dev.dump())
        hit = None
        for t in todo:
            n = find_title(nodes, t)
            if n:
                hit = (t, n)
                break
        if not hit:
            shell("uitest uiInput swipe 540 800 540 2000 450")
            time.sleep(1.6)
            continue
        t, n = hit
        todo.remove(t)
        idx += 1
        x, y = n["c"]
        shell(f"uitest uiInput click {x} {y}")
        time.sleep(3.0)
        rec = {"target": t}
        top_nodes = text_nodes(dev.dump())
        rec["top"] = top_nodes
        shot_top = dev.shot(f"s{idx}_top")
        shell("uitest uiInput swipe 540 1900 540 900 450")
        time.sleep(1.8)
        mid_nodes = text_nodes(dev.dump())
        rec["mid"] = mid_nodes
        shot_mid = dev.shot(f"s{idx}_mid")
        rec["shots"] = [shot_top, shot_mid]
        with open(os.path.join(a.out, f"sample_{idx:02d}.json"), "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
        print(f"=== sample_{idx:02d} {t} ===")
        for tag, nodes_ in (("top", top_nodes), ("mid", mid_nodes)):
            for m in nodes_:
                tx = m["text"].replace("\n", "⏎")
                r = m["rect"]
                print(f"  {tag} {m['c'][0]:4d},{m['c'][1]:4d} {r[2]-r[0]:4d}x{r[3]-r[1]:<4d} {'*' if m['clk'] else ' '} {tx[:700]}")
        shell("uitest uiInput keyEvent Back")
        time.sleep(2.2)
    print("-- remaining:", todo)


if __name__ == "__main__":
    main()
