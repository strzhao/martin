#!/usr/bin/env python3
"""note_gate — executable quality gate for a dianping note draft.

  note_gate.py --note note.md --facts facts.json --review review.md [--images 12]

Exit 1 when any ✗ block fires. Every number in the title/cover/body must be listed
in facts.json `numbers` with its 口径; scene words must come from the user's own
material; dish verdicts must match the user's; unevaluated dishes must not be
evaluated; the note must not be a re-paragraphing of the published review.
"""
import argparse
import json
import re
import sys

SUPERLATIVE = r"最好吃|最好喝|全网第一|全[市杭]第一|第一名|顶级|极致|绝无仅有|独家|秒杀|百分百|史上最|全国最|全城最"
HARD_SELL = r"赶紧冲|快去买|速冲|手慢无|错过后悔|不去血亏|必须安排|一定要去|强烈推荐"
MERCHANT = r"限时优惠|下单立减|到店即送|本店|为您打造|欢迎光临"
AI_CLICHE = r"值得一提的是|总的来说|总而言之|不得不说|毫无疑问|氛围感拉满|沉浸式|匠心打造|味蕾的盛宴|视觉盛宴"
CONTACT = r"微信|vx|VX|加我|手机号|二维码|电话\s*\d"
BUZZ = r"绝绝子|yyds|谁懂啊|宝藏|家人们|狠狠爱住|天花板"
SCENE = (r"(?:我们|我)?(?:临时起意|特意|专程|慕名而来|路过|刷到|纠结|抱着[^，。]{0,6}好奇|排了?队|等位|等了\d+|翻台)"
         r"|和(?:朋友|同事|闺蜜|对象|男朋友|女朋友|爸妈|孩子|娃)|带(?:朋友|同事|闺蜜|娃|孩子|爸妈)")
PRACTICAL = {"停车": r"停车", "包间": r"包间", "营业/开门/只开到": r"营业|开门|只开到|关门",
             "周末": r"周末", "预约/预订/订座": r"预约|预订|订座", "地铁": r"地铁", "折扣": r"\d\.\d折|\d折"}
EVAL_WORDS = r"好吃|必点|推荐|不错|鲜|嫩|香|绝|踩雷|难吃|不行|惊艳|上头|好吃到"
VERDICTS = ["不推荐", "避雷", "踩雷", "必点", "很推荐", "推荐"]


def squash(s):
    return re.sub(r"[\s\W_]+", "", s or "")


def ngrams(s, n):
    s = squash(s)
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def parse_note(path):
    sections, cur = {}, None
    for line in open(path, encoding="utf-8"):
        m = re.match(r"^#\s*(标题|封面文字|正文|标签)\s*$", line.strip())
        if m:
            cur = m.group(1)
            sections[cur] = []
            continue
        if line.startswith("# ") and cur is None:
            continue
        if cur:
            sections[cur].append(line.rstrip("\n"))
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def review_body(path):
    txt = open(path, encoding="utf-8").read()
    m = re.search(r"##\s*点评正文\s*\n(.*?)(?=\n##\s)", txt, re.S)
    body = m.group(1) if m else txt
    return re.sub(r"标签：.*", "", body, flags=re.S).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--note", required=True)
    ap.add_argument("--facts", required=True)
    ap.add_argument("--review", required=True)
    ap.add_argument("--images", type=int, default=0)
    a = ap.parse_args()
    note = parse_note(a.note)
    facts = json.load(open(a.facts, encoding="utf-8"))
    issues = []
    blk = lambda code, msg: issues.append(("block", code, msg))
    warn = lambda code, msg: issues.append(("warn", code, msg))
    info = lambda code, msg: issues.append(("info", code, msg))

    title, cover, body, tags = (note.get(k, "") for k in ("标题", "封面文字", "正文", "标签"))
    if not title or not body:
        blk("结构", "缺标题或正文（note.md 需要「# 标题」「# 正文」两节）")
        for lv, c, m in issues:
            print(("✗" if lv == "block" else "!"), f"[{lv}] {c}: {m}")
        sys.exit(1)

    # 1. numbers with provenance + 口径
    allowed = {str(n["value"]): n for n in facts.get("numbers", [])}
    text_for_nums = "\n".join([title, cover, body])
    for num in sorted(set(re.findall(r"\d+(?:\.\d+)?", text_for_nums)), key=lambda x: (len(x), x)):
        if num not in allowed:
            blk("数字出处", f"数字 {num} 不在 facts.numbers 里（标题/封面/正文出现的每个数字都要有出处和口径）")
        elif allowed[num].get("confirm"):
            warn("数字待确认", f"{num}（{allowed[num].get('meaning')}）待用户确认：{allowed[num]['confirm']}")

    # 2. banned words
    for name, pat in (("广告法极限词", SUPERLATIVE), ("硬推销", HARD_SELL), ("商家口吻", MERCHANT),
                      ("AI套话", AI_CLICHE), ("站外联系方式", CONTACT)):
        for m in re.finditer(pat, title + "\n" + body):
            if name == "广告法极限词" and m.group(0) == "第一名":
                continue
            blk(name, f"「{m.group(0)}」")
    for m in re.finditer(BUZZ, body):
        warn("网感词", f"「{m.group(0)}」真实高互动笔记里常见，可用，但别堆砌")

    # 3. scene words must exist in the user's own material
    src = squash(" ".join(facts.get("source_text", [])))
    for m in re.finditer(SCENE, body):
        if squash(m.group(0)) not in src:
            blk("疑似编造场景", f"「{m.group(0)}」在用户口述/评价/事实卡里找不到出处")
    public = squash(json.dumps(facts.get("public", {}), ensure_ascii=False))
    for label, pat in PRACTICAL.items():
        if re.search(pat, body) and not re.search(pat, public):
            blk("门店信息无出处", f"正文提到「{label}」，但 facts.public 里没有对应信息")

    # 4. dish verdicts
    exp = facts.get("experience", {})
    for d in exp.get("dishes", []):
        name = d["name"]
        hits = [ln for ln in body.split("\n") if name in ln]
        if not hits:
            info("菜品", f"「{name}」笔记未提及")
            continue
        for ln in hits:
            vs = [v for v in VERDICTS if v in ln]
            if vs and vs[0] != d["verdict"]:
                blk("评价强度被改", f"「{name}」用户={d['verdict']}，笔记={vs[0]}：{ln.strip()[:40]}")
    for name in exp.get("unevaluated", []):
        for ln in body.split("\n"):
            if name in ln and re.search(EVAL_WORDS, ln):
                blk("未评价的菜写了评价", f"「{name}」用户没评价：{ln.strip()[:50]}")

    # 5. overlap with the published review
    rv = review_body(a.review)
    ng, rg = ngrams(body, 4), ngrams(rv, 4)
    inter = ng & rg
    cont = len(inter) / max(1, len(ng))
    if cont > 0.45:
        blk("与评价重合", f"笔记 4-gram 有 {cont:.0%} 出自已发布评价（上限 45%）")
    elif cont > 0.30:
        warn("与评价重合", f"笔记 4-gram 有 {cont:.0%} 出自已发布评价，角度再错开一点")
    else:
        info("与评价重合", f"{cont:.0%}（可接受）")
    first = squash(rv)[:40]
    if squash(body)[:20] and squash(body)[:12] in first:
        warn("开头卖点重复", "笔记开头与评价开头雷同")

    # 6. structure (thresholds from real feed samples, see references/note-playbook.md)
    n = len(squash(body))
    if n < 100:
        blk("正文过短", f"{n} 字，平台优质门槛 100 字")
    elif n > 450:
        warn("正文偏长", f"{n} 字，真实高互动笔记多在 120–300 字")
    else:
        info("字数", f"{n} 字")
    tl = len(squash(title))
    if tl > 24:
        blk("标题过长", f"{tl} 字")
    elif tl > 20:
        warn("标题偏长", f"{tl} 字，前 8 字要能独立成钩子")
    if re.search(r"\*\*|^##", body, re.M):
        blk("格式", "正文含 Markdown 标记，点评笔记不渲染 ** 或 ##")
    for ln in body.split("\n"):
        if len(ln.strip()) > 45:
            warn("长行", f"{len(ln.strip())} 字：{ln.strip()[:30]}…（真实笔记一行一句）")
    if re.search(r"[\"']", body + title):
        warn("引号", "中英文引号混用，中文里用「」")
    tag_list = [t for t in re.split(r"\s+", tags) if t]
    if not 3 <= len(tag_list) <= 5:
        warn("标签数", f"{len(tag_list)} 个，建议 3–5 个")
    for t in tag_list:
        if not t.startswith("#") or len(t) < 2 or "#" in t[1:]:
            blk("标签格式", f"「{t}」应为 #话题，中间不留空格")
    if a.images:
        if a.images < 3:
            blk("图片数", f"{a.images} 张，平台优质门槛 3 张")
        elif a.images < 6:
            warn("图片数", f"{a.images} 张，真实高互动笔记 9–13 张")
        else:
            info("图片数", f"{a.images} 张")
    emo = len(re.findall(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2705\u274C]", body))
    if emo > 8:
        warn("emoji", f"{emo} 个，别堆砌")

    out = 0
    for lv, c, m in issues:
        print(("✗" if lv == "block" else "!" if lv == "warn" else "·"), f"[{lv}] {c}: {m}")
        out |= lv == "block"
    print("结果:", "BLOCK" if out else "PASS")
    sys.exit(1 if out else 0)


if __name__ == "__main__":
    main()
