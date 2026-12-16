#!/usr/bin/env python3
"""Print the on-screen text nodes of the HarmonyOS 点评 app with physical-pixel centers.

Wraps dpctl's Device.dump() (uitest dumpLayout) so navigation can be text-located
instead of coordinate-guessed. Bounds in the dump are PHYSICAL px — feed the
printed centers straight into `uitest uiInput click`.

  dptexts.py texts [--images]      all text nodes in doc order (deduped)
  dptexts.py find 关键词            nodes whose text contains the keyword
  dptexts.py shot NAME              screenshot into <workdir>/shots/
"""
import argparse
import json
import os
import sys

sys.path.insert(0, "/Users/stringzhao/workspace/dpctl")
from dpctl.device import Device  # noqa: E402
from dpctl.uitree import walk, parse_bounds, center  # noqa: E402

SERIAL = os.environ.get("DP_SERIAL", "77TYD26826028730")
WORKDIR = os.environ.get("DP_WORKDIR", "/tmp/dpctl-run/note")


def nodes(tree, images=False):
    out, seen = [], set()
    for n in walk(tree):
        a = n.get("attributes", {}) or {}
        b = a.get("bounds")
        if not b:
            continue
        try:
            r = parse_bounds(b)
        except ValueError:
            continue
        t = (a.get("text") or "").strip()
        w, h = r[2] - r[0], r[3] - r[1]
        if t:
            key = (t, r)
            if key in seen:
                continue
            seen.add(key)
            out.append(("T", a.get("clickable") in (True, "true", "True"), center(r), (w, h), a.get("type", ""), t))
        elif images and a.get("type") == "Image" and w >= 200 and h >= 200:
            out.append(("I", a.get("clickable") in (True, "true", "True"), center(r), (w, h), "Image", ""))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["texts", "find", "shot"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--images", action="store_true")
    ap.add_argument("--serial", default=SERIAL)
    ap.add_argument("--workdir", default=WORKDIR)
    a = ap.parse_args()
    dev = Device(serial=a.serial, workdir=a.workdir)
    if a.cmd == "shot":
        print(dev.shot(a.arg or "shot"))
        return
    tree = dev.dump()
    rows = nodes(tree, images=a.images)
    if a.cmd == "find":
        rows = [r for r in rows if a.arg in r[5]]
    for kind, clk, (cx, cy), (w, h), typ, t in rows:
        flag = "*" if clk else " "
        print(f"{kind}{flag} {cx:4d},{cy:4d} {w:4d}x{h:<4d} {typ[:12]:<12} {t[:400]!r}")


if __name__ == "__main__":
    main()
