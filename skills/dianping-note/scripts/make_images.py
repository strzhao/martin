#!/usr/bin/env python3
"""Build the 3:4 publish set (1080x1440) for a note from the visit's photos and app screenshots.

  make_images.py --manifest dist/<note>/images.json

Manifest:
  {"src_dir": "<visit folder>", "cache": "/tmp/dn-sys/full",
   "outputs": [
     {"name": "01_cover_A", "file": "IMG_x.heic", "center": [0.66, 0.56], "h": 0.82},
     {"name": "11_bill", "file": "screenshot_x.jpg", "box": [0.05, 0.09, 0.95, 0.89], "enhance": false}]}

`center`/`h` describe a 3:4 window on the source (fractions of height); `box` is an explicit
fractional crop that is then center-fitted to 3:4. HEIC is converted with sips into `cache`.
"""
import argparse
import json
import os
import subprocess

from PIL import Image, ImageEnhance, ImageFilter, ImageStat

W, H = 1080, 1440


def load(src_dir, cache, name):
    os.makedirs(cache, exist_ok=True)
    src = os.path.join(src_dir, name)
    root, ext = os.path.splitext(name)
    if ext.lower() in (".heic",):
        jpg = os.path.join(cache, root + ".jpg")
        if not os.path.exists(jpg):
            subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "92", src, "--out", jpg],
                           check=True, capture_output=True)
        src = jpg
    return Image.open(src).convert("RGB")


def enhance(im):
    """Half-strength white balance + gentle lift. Indoor shots come out yellow and flat;
    a full gray-world correction tints white plates pink, so lift toward the brightest
    channel and only by half."""
    means = ImageStat.Stat(im).mean
    top = max(means)
    im = Image.merge("RGB", [c.point(lambda v, m=mx: max(0, min(255, v * ((top / m) ** 0.5))))
                             for c, mx in zip(im.split(), means)])
    im = ImageEnhance.Brightness(im).enhance(1.02)
    im = ImageEnhance.Contrast(im).enhance(1.07)
    im = ImageEnhance.Color(im).enhance(1.12)
    return im.filter(ImageFilter.UnsharpMask(radius=2, percent=50, threshold=3))


def fit(im, box=None, center=None, h=None, pad=False):
    w, hh = im.size
    if box:
        x0, y0, x1, y1 = box
        im = im.crop((int(x0 * w), int(y0 * hh), int(x1 * w), int(y1 * hh)))
    elif center:
        ch = h * hh
        cw = ch * 3 / 4
        cx, cy = center[0] * w, center[1] * hh
        x0 = min(max(0, cx - cw / 2), w - cw)
        y0 = min(max(0, cy - ch / 2), hh - ch)
        im = im.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch)))
    # fit to 3:4: pad (screenshots keep every column) or center-crop the longer side
    w, hh = im.size
    if pad:
        canvas = Image.new("RGB", (W, H), "white")
        r = min(W / w, H / hh)
        im = im.resize((int(w * r), int(hh * r)), Image.LANCZOS)
        canvas.paste(im, ((W - im.size[0]) // 2, (H - im.size[1]) // 2))
        return canvas
    if w / hh > 3 / 4:
        nw = int(hh * 3 / 4)
        x0 = (w - nw) // 2
        im = im.crop((x0, 0, x0 + nw, hh))
    else:
        nh = int(w * 4 / 3)
        y0 = (hh - nh) // 2
        im = im.crop((0, y0, w, y0 + nh))
    return im.resize((W, H), Image.LANCZOS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    a = ap.parse_args()
    man = json.load(open(a.manifest, encoding="utf-8"))
    out_dir = os.path.join(os.path.dirname(os.path.abspath(a.manifest)), "img")
    os.makedirs(out_dir, exist_ok=True)
    for o in man["outputs"]:
        im = load(man["src_dir"], man.get("cache", "/tmp/dn-sys/full"), o["file"])
        im = fit(im, box=o.get("box"), center=o.get("center"), h=o.get("h"), pad=o.get("pad", False))
        if o.get("enhance", True):
            im = enhance(im)
        p = os.path.join(out_dir, o["name"] + ".jpg")
        im.save(p, quality=88, optimize=True)
        print(f"{o['name']:16s} {os.path.getsize(p)//1024:4d} KB  <- {o['file'][:24]}")


if __name__ == "__main__":
    main()
