#!/usr/bin/env python3
"""列出能写笔记的候选队列：扫素材夹，读 review.md 里的总评，排除已发过笔记的。

  queue.py [--root <素材根目录>] [--on 2026-12-17] [--days 60] [--markdown]

规则（用户定）：先发总评 5.0 的，5.0 用完发 4.5 的，4.0 不发（2026-12-15 / 12-16）；
同一档按素材日期新→旧；素材离发布日超过 60 天的默认放弃；一天最多一篇。

review.md 的星级有两种写法，都要认——
  A. 「- 星级：总评5星（定调5分）…」「总评：4.5」        写评价时定的
  B. 「发布信息：2026-11-04 10:39 星级4.5(口4.5/环4.0/服4.5)…」 实际发出去的
有 B 用 B（实际发布口径），没有再用 A。
"""
import argparse
import datetime as dt
import os
import re

DEFAULT_ROOT = "/Volumes/stringzhao_主空间/大众点评"
TIERS = ("5.0", "4.5")  # 顺序即优先级；4.0 不发


def parse_date(s):
    return dt.date.fromisoformat(s)


def _norm(x):
    return f"{float(x):.1f}"   # 「总评5星」抓到的是 "5"，要归一成 "5.0" 才对得上档位


def rating_of(text):
    m = re.search(r"发布信息[^\n]*?星级\s*(\d(?:\.\d)?)", text)
    if m:
        return _norm(m.group(1)), "发布信息"
    for line in text.splitlines():
        if "总评" in line:
            m = re.search(r"总评[^\d]{0,6}(\d(?:\.\d)?)", line)
            if m:
                return _norm(m.group(1)), "总评行"
            break
    return None, None


def review_published_on(text):
    m = re.search(r"发布信息[：:]\s*(\d{4}-\d{2}-\d{2})", text)
    return m.group(1) if m else None


def scan(root, on, days):
    rows = []
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if name.startswith(".") or not os.path.isdir(p):
            continue
        m = re.match(r"(\d{4}-\d{2}-\d{2})_(.+?)_([^_]+)_¥", name)
        if not m:
            continue  # 旧命名（20260607_店名_商圈）没有餐段和金额，评分也没有总评行，不进队列
        rm = os.path.join(p, "review.md")
        if not os.path.exists(rm):
            continue
        text = open(rm, encoding="utf-8", errors="replace").read()
        rating, how = rating_of(text)
        files = os.listdir(p)
        photos = sum(1 for f in files if f.lower().endswith((".heic", ".jpg", ".jpeg", ".png")) and not f.startswith("screenshot"))
        shots = sum(1 for f in files if f.startswith("screenshot"))
        rows.append(dict(
            date=parse_date(m.group(1)), meal=m.group(2), store=m.group(3), folder=name,
            rating=rating, how=how, published=review_published_on(text),
            photos=photos, shots=shots, noted=os.path.exists(os.path.join(p, ".noted")),
            age=(on - parse_date(m.group(1))).days, has_feedback=os.path.exists(os.path.join(p, "feedback.txt")),
        ))
    return rows


def queue(rows, days):
    out = {}
    for tier in TIERS:
        sel = [r for r in rows if r["rating"] == tier]
        sel.sort(key=lambda r: r["date"], reverse=True)
        out[tier] = sel
    other = [r for r in rows if r["rating"] not in TIERS and not r["noted"]]
    return out, other


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--on", default=dt.date.today().isoformat(), help="打算发布的那天")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--markdown", action="store_true", help="输出成 published.md 里的表格")
    a = ap.parse_args()
    on = parse_date(a.on)
    rows = scan(a.root, on, a.days)
    q, other = queue(rows, a.days)

    def state(r):
        if r["noted"]:
            return "已发笔记"
        if r["age"] > a.days:
            return f"超 {a.days} 天（{r['age']} 天）"
        warn = []
        if r["photos"] < 6:
            warn.append("照片不足 6 张")
        if not r["shots"]:
            warn.append("没有 App 截图")
        return "可发" + ("，但" + "、".join(warn) if warn else "")

    for tier in TIERS:
        sel = q[tier]
        print(f"## 总评 {tier}（{len(sel)} 家，新→旧）" if not a.markdown else f"### 总评 {tier}（{len(sel)} 家）")
        print()
        print("| 素材日期 | 店 | 素材 | 评价发布日 | 照片/截图 | 距发布天数 | 状态 |")
        print("|---|---|---|---|---|---|---|")
        for r in sel:
            print(f"| {r['date']} | {r['store']} | {r['meal']} | {r['published'] or '—'} | {r['photos']}/{r['shots']} | "
                  f"{r['age']} | {state(r)} |")
        print()
    if not a.markdown:
        print(f"（另有 {len(other)} 家总评不在 {'、'.join(TIERS)} 的，不进队列）")
        low = sorted(other, key=lambda r: r["date"], reverse=True)
        for r in low[:12]:
            print(f"  {r['date']} {r['store']} 总评 {r['rating'] or '读不出'}（{r['how'] or '无'}）")


if __name__ == "__main__":
    main()
