#!/usr/bin/env python3
"""Render the acceptance preview (real 点评 layout + feed cards) for a note draft.

  build_preview.py --dir dist/<note> [--cover 01_cover_A]

Reads note.md, facts.json and img/ in --dir, writes preview/index.html + preview/img/.
Layout constants mirror a real note detail capture (1080x2406 @3x => 360vp wide):
author bar 33-90vp, 3:4 image 90-570vp, POI chip ~610vp, title 18vp, body 16vp/1.85,
blue topic hashtags at the end of the body (as rendered on 2026-12-16), store card,
"刚刚 浙江 · 作者声明：含有AI生成内容 · 浏览 0", bottom bar "真实发声，言之有物" + like/star/comment.
"""
import argparse
import html
import json
import os
import re
import shutil

TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>验收预览 · {{title}}</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box;-webkit-tap-highlight-color:transparent}}
body{{background:#e9e9ec;font-family:-apple-system,"PingFang SC","HarmonyOS Sans SC","Helvetica Neue",sans-serif;color:#111}}
.wrap{{max-width:430px;margin:0 auto}}
.hd{{padding:14px 16px 6px;color:#8a8a8e;font-size:12px;line-height:1.6}}
.hd b{{color:#ff6633}}
h2.sec{{font-size:13px;color:#666;font-weight:600;padding:14px 16px 8px}}
/* feed */
.feed{{background:#fff;padding:6px 5px 10px;display:grid;grid-template-columns:1fr 1fr;gap:6px}}
.card .cv{{position:relative;width:100%;aspect-ratio:3/4;background:#eee;overflow:hidden}}
.card .cv img{{width:100%;height:100%;object-fit:cover;display:block}}
.card .cat{{position:absolute;left:6px;top:6px;background:rgba(255,255,255,.9);color:#333;font-size:10px;padding:1px 6px;border-radius:3px}}
.card h3{{font-size:16px;line-height:1.35;font-weight:500;padding:7px 3px 0;color:#111;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}}
.card .au{{display:flex;align-items:center;gap:5px;padding:7px 3px 4px;font-size:11px;color:#666}}
.card .av{{width:18px;height:18px;border-radius:50%;background:#ddd;color:#777;font-size:10px;display:flex;align-items:center;justify-content:center}}
.card .lv{{background:linear-gradient(90deg,#8a5cff,#b08cff);color:#fff;font-size:9px;padding:0 4px;border-radius:6px;line-height:14px}}
.card .lk{{margin-left:auto;display:flex;align-items:center;gap:3px;color:#333}}
.card .lk svg{{width:15px;height:15px}}
.ab{{display:flex;justify-content:space-between;padding:0 6px 4px;font-size:11px;color:#999}}
/* detail */
.app{{background:#fff;position:relative;padding-bottom:calc(64px + env(safe-area-inset-bottom))}}
.sb{{height:30px;display:flex;justify-content:space-between;align-items:center;padding:0 18px;font-size:13px;font-weight:600;color:#111}}
.sb .r{{display:flex;gap:5px;align-items:center}}
.sb i{{display:inline-block;width:14px;height:8px;border:1px solid #111;border-radius:2px}}
.bar{{height:60px;display:flex;align-items:center;padding:0 12px;gap:10px}}
.bar .bk svg{{width:22px;height:22px}}
.bar .av{{width:30px;height:30px;border-radius:50%;background:linear-gradient(135deg,#ffb56b,#ff8c42);color:#fff;font-size:14px;display:flex;align-items:center;justify-content:center}}
.bar .nm{{font-size:16px;font-weight:600;line-height:1.1}}
.badge{{display:inline-flex;align-items:center;margin-top:3px;border-radius:4px;overflow:hidden;font-size:9px;line-height:14px;background:linear-gradient(90deg,#a98bff,#c9b6ff);color:#fff}}
.badge i{{font-style:normal;background:#7b5cff;padding:0 4px}}
.badge s{{text-decoration:none;padding:0 4px}}
.bar .sh{{margin-left:auto}} .bar .sh svg{{width:22px;height:22px}}
.bar .more{{margin-left:14px;font-size:22px;font-weight:700;line-height:1;letter-spacing:1px}}
.viewer{{position:relative;background:#000}}
.slides{{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;aspect-ratio:3/4}}
.slides img{{width:100%;flex:0 0 100%;scroll-snap-align:center;object-fit:cover;display:block}}
.cnt{{position:absolute;right:10px;top:10px;background:rgba(0,0,0,.45);color:#fff;font-size:12px;padding:1px 7px;border-radius:10px}}
.dots{{position:absolute;left:0;right:0;bottom:9px;display:flex;justify-content:center;gap:5px}}
.dots i{{width:6px;height:6px;border-radius:50%;background:rgba(255,255,255,.75)}} .dots i.on{{background:#ff6633}}
.poi{{display:inline-flex;align-items:center;gap:3px;margin:12px 0 0 16px;background:#f4f4f5;color:#333;font-size:13px;padding:3px 8px;border-radius:4px}}
.poi svg{{width:12px;height:12px}}
h1.t{{font-size:18px;font-weight:600;line-height:1.4;padding:12px 16px 0;color:#111}}
.body{{padding:10px 16px 0;font-size:16px;line-height:1.85;color:#222;white-space:pre-wrap;word-break:break-word}}
.tp{{color:#3b7cf6}}
.store{{margin:16px 12px 0;background:#fff;border-radius:8px;box-shadow:0 1px 8px rgba(0,0,0,.08);padding:12px}}
.st1{{display:flex;gap:10px}}
.st1 img{{width:64px;height:64px;border-radius:6px;object-fit:cover}}
.st1 .n{{font-size:15px;font-weight:600;line-height:1.3}} .st1 .n small{{font-size:12px;color:#888;font-weight:400}}
.stars{{display:flex;align-items:center;gap:4px;margin-top:5px;font-size:12px;color:#888}}
.stars b{{color:#ff6633;font-size:13px}} .stars .st{{color:#ff6633;letter-spacing:-1px;font-size:13px}}
.rank{{display:inline-flex;align-items:center;gap:4px;margin-top:6px;font-size:12px;color:#c77a2b}}
.rank i{{font-style:normal;background:#ffb36b;color:#fff;font-size:10px;padding:0 3px;border-radius:2px}}
.rank s{{text-decoration:none;background:#fff1e3;padding:1px 5px;border-radius:2px}}
.st1 .fav{{margin-left:auto;text-align:center;color:#666;font-size:11px}} .st1 .fav svg{{width:22px;height:22px;display:block;margin:4px auto 0}}
.offer{{display:flex;align-items:center;gap:6px;margin-top:10px;padding-top:10px;border-top:1px solid #f0f0f0;font-size:13px;color:#333}}
.offer i{{font-style:normal;color:#ff6633;font-size:12px}} .offer em{{font-style:normal;background:#ffe9dc;color:#ff6633;font-size:11px;padding:0 4px;border-radius:2px}}
.offer .ar{{margin-left:auto;color:#999}}
.rel{{padding:18px 0 8px;text-align:center;font-size:15px;font-weight:600}}
.cta{{position:fixed;bottom:0;left:50%;transform:translateX(-50%);width:100%;max-width:430px;background:#fff;border-top:.5px solid #eee;display:flex;align-items:center;gap:14px;padding:10px 14px calc(10px + env(safe-area-inset-bottom));z-index:5}}
.cta .in{{flex:1;background:#f4f4f5;border-radius:18px;color:#999;font-size:15px;padding:9px 14px}}
.cta .a{{display:flex;align-items:center;gap:4px;color:#111;font-size:14px}} .cta svg{{width:24px;height:24px}}
/* notes */
.notes{{background:#fff;margin-top:10px;padding:4px 16px 22px;font-size:14px;line-height:1.75;color:#333}}
.notes h4{{font-size:14px;margin:12px 0 4px}}
.notes li{{margin-left:18px;margin-bottom:4px}}
.notes .old a{{color:#3b7cf6}}
.meta{{padding:12px 16px 0;font-size:13px;color:#999}} .meta .ai{{margin-left:10px}}
.views{{padding:6px 16px 0;font-size:13px;color:#999}}
</style></head><body><div class="wrap">
<div class="hd">📝 验收预览 · 按真机截图还原点评笔记版式 · {{status}}。第一块是信息流双列卡片（封面 A/B 二选一），第二块是详情页。</div>
<h2 class="sec">① 信息流里的样子（卡片宽度 = 真实半屏）</h2>
<div class="feed">{{feed_cards}}</div>
<div class="ab"><span>封面 A：{{cover_a_label}}</span><span>封面 B：{{cover_b_label}}</span></div>
<h2 class="sec">② 详情页（封面 A）</h2>
<div class="app">
<div class="sb"><span>00:30</span><span class="r"><i></i><i></i><i></i></span></div>
<div class="bar"><span class="bk"><svg viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="2.2" stroke-linecap="round"><path d="M15 5l-7 7 7 7"/></svg></span>
<span class="av">熊</span><span><div class="nm">{{author}}</div><span class="badge"><i>{{level}}</i><s>生活家</s></span></span>
<span class="sh"><svg viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 13v6a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-6"/><path d="M12 15V4"/><path d="M8 8l4-4 4 4"/></svg></span><span class="more">···</span></div>
<div class="viewer"><div class="slides" id="sl">{{slides}}</div><div class="cnt"><span id="cur">1</span>/{{n}}</div><div class="dots" id="dots">{{dots}}</div></div>
<div class="poi"><svg viewBox="0 0 24 24" fill="#333"><path d="M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z"/></svg>{{poi}}</div>
<h1 class="t">{{title}}</h1>
<div class="body">{{body}}{{tags}}</div>
<div class="store"><div class="st1"><img src="img/store_thumb.jpg" alt=""><div><div class="n">{{store_name}}</div>
<div class="stars"><span class="st">{{stars}}</span><b>{{store_rating}}</b><span>{{store_reviews}}</span><span>{{store_cuisine}}</span></div>
<span class="rank"><i>榜</i><s>{{store_rank}}</s></span></div><div class="fav"><svg viewBox="0 0 24 24" fill="none" stroke="#666" stroke-width="1.8" stroke-linejoin="round"><path d="M12 3l2.7 5.6 6.1.8-4.5 4.3 1.1 6.1L12 16.9l-5.4 2.9 1.1-6.1L3.2 9.4l6.1-.8z"/></svg></div></div>
{{store_row}}</div>
<div class="meta">刚刚 {{ip_loc}}{{ai_decl}}</div>
<div class="views">{{views}}</div>
<div class="rel">相关推荐</div>
</div>
<div class="cta"><div class="in">真实发声，言之有物</div>
<span class="a"><svg viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="1.8"><path d="M12 20s-7-4.4-7-9.5A3.8 3.8 0 0 1 12 8a3.8 3.8 0 0 1 7 2.5C19 15.6 12 20 12 20z"/></svg>0</span>
<span class="a"><svg viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="1.8" stroke-linejoin="round"><path d="M12 3l2.7 5.6 6.1.8-4.5 4.3 1.1 6.1L12 16.9l-5.4 2.9 1.1-6.1L3.2 9.4l6.1-.8z"/></svg>0</span>
<span class="a"><svg viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="1.8" stroke-linejoin="round"><path d="M4 5h16v11H9l-5 4z"/></svg>0</span></div>
<div class="notes">{{notes}}</div>
</div>
<script>
const s=document.getElementById('sl'),c=document.getElementById('cur'),d=document.getElementById('dots');
s.addEventListener('scroll',()=>{{const i=Math.round(s.scrollLeft/s.clientWidth);c.textContent=Math.min(i+1,{{n}});[...d.children].forEach((x,j)=>x.className=j===i?'on':'');}});
</script></body></html>"""


def parse_note(path):
    sections, cur = {}, None
    for line in open(path, encoding="utf-8"):
        m = re.match(r"^#\s*(标题|封面文字|正文|标签)\s*$", line.strip())
        if m:
            cur = m.group(1)
            sections[cur] = []
            continue
        if cur:
            sections[cur].append(line.rstrip("\n"))
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--cover-a", default="01_cover_A")
    ap.add_argument("--cover-b", default="01_cover_B")
    a = ap.parse_args()
    note = parse_note(os.path.join(a.dir, "note.md"))
    facts = json.load(open(os.path.join(a.dir, "facts.json"), encoding="utf-8"))
    meta = json.load(open(os.path.join(a.dir, "preview.json"), encoding="utf-8"))
    prev = os.path.join(a.dir, "preview")
    os.makedirs(os.path.join(prev, "img"), exist_ok=True)
    for f in os.listdir(os.path.join(a.dir, "img")):
        shutil.copy(os.path.join(a.dir, "img", f), os.path.join(prev, "img", f))

    st = facts["public"]["store"]
    gb = facts["public"].get("groupbuy") or {}  # 单点店无团购，预览相应字段留空
    cover_a = a.cover_a if os.path.exists(os.path.join(a.dir, "img", a.cover_a + ".jpg")) else "01_cover_A"
    gallery = [cover_a] + [g for g in meta["gallery"] if g != cover_a]
    slides = "".join(f'<img src="img/{g}.jpg" alt="">' for g in gallery)
    dots = "".join('<i class="on"></i>' if i == 0 else "<i></i>" for i in range(len(gallery)))
    body = html.escape(note["正文"]).replace("\n", "\n")
    tags = "".join(f' <span class="tp">{html.escape(t)}</span>' for t in note["标签"].split())
    heart = '<svg viewBox="0 0 24 24" fill="none" stroke="#333" stroke-width="1.8"><path d="M12 20s-7-4.4-7-9.5A3.8 3.8 0 0 1 12 8a3.8 3.8 0 0 1 7 2.5C19 15.6 12 20 12 20z"/></svg>'
    cards = ""
    for key, label in ((cover_a, meta["cover_labels"].get(cover_a, "封面 A")),
                       (a.cover_b, meta["cover_labels"].get(a.cover_b, "封面 B"))):
        cards += (f'<div class="card"><div class="cv"><img src="img/{key}.jpg" alt=""><span class="cat">美食</span></div>'
                  f'<h3>{html.escape(note["标题"])}</h3><div class="au"><span class="av">熊</span>{meta["author"]}'
                  f'<span class="lv">{meta["level"]}</span><span class="lk">{heart}0</span></div></div>')
    star = "★" * int(float(st["rating"])) + ("☆" if float(st["rating"]) % 1 else "")
    if meta.get("store_extra"):
        store_row = f'<div class="offer"><span>{html.escape(meta["store_extra"])}</span><span class="ar">›</span></div>'
    elif meta.get("offer_name"):
        store_row = (f'<div class="offer"><i>优惠·</i><span>{html.escape(str(meta["offer_name"]))}</span>'
                     f'<b style="color:#ff6633">¥{html.escape(str(meta.get("offer_price", "")))}</b><em>热销</em><span class="ar">›</span></div>')
    else:
        store_row = ""
    out = (TEMPLATE.replace("{{feed_cards}}", cards).replace("{{slides}}", slides).replace("{{dots}}", dots)
           .replace("{{title}}", html.escape(note["标题"])).replace("{{body}}", body).replace("{{tags}}", tags)
           .replace("{{n}}", str(len(gallery))).replace("{{poi}}", html.escape(f'{st["name"]} · {st["rating"]}星'))
           .replace("{{stars}}", star).replace("{{notes}}", meta["notes_html"])
           .replace("{{cover_a_label}}", meta["cover_labels"].get(cover_a, "封面 A"))
           .replace("{{cover_b_label}}", meta["cover_labels"].get(a.cover_b, "封面 B"))
           .replace("{{status}}", meta.get("status_html", "<b>未发布</b>")).replace("{{store_row}}", store_row)
           .replace("{{ip_loc}}", html.escape(meta.get("ip_loc", "浙江")))
           .replace("{{ai_decl}}", " <span class=\"ai\">ⓘ 作者声明：含有AI生成内容</span>" if meta.get("ai_declared", True) else "")
           .replace("{{views}}", "👁 浏览 " + html.escape(str(meta.get("views", "0")))))
    for k in ("author", "level", "store_name", "store_dist", "store_rating", "store_reviews", "store_cuisine",
              "store_rank", "offer_name", "offer_price"):
        out = out.replace("{{" + k + "}}", html.escape(str(meta.get(k, st.get(k, gb.get(k, ""))))))
    out = out.replace("{{", "{").replace("}}", "}")  # CSS/JS braces are doubled in the template
    open(os.path.join(prev, "index.html"), "w", encoding="utf-8").write(out)
    print("preview written:", os.path.join(prev, "index.html"), "gallery", len(gallery))


if __name__ == "__main__":
    main()
