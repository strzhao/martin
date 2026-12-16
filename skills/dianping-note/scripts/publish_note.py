#!/usr/bin/env python3
"""大众点评笔记上机发布 —— 华为畅享 90 Plus（HarmonyOS）分步驱动。

首跑实证：2026-12-16 随园食单 → https://m.dianping.com/feeddetail/555481797
（11:37 发布，9 图 208 字 4 话题，挂门店，作者声明「含有AI生成内容」）。

一条命令对应首跑里做过的一步，按顺序跑：

  publish_note.py open                     # 占用检查（DEVICE_IN_USE → 退出码 3，停，不强占）
  publish_note.py export --dir dist/<x>    # note.md → title.txt / body.txt（不碰设备）
  publish_note.py push --dir dist/<x>      # 图倒序推入相册：封面最后推 = 时间戳最新 = 选图器第一格
  …（导航：我的 → 发笔记 → 系统选图器）…
  publish_note.py pick --n 9               # 按视觉序点 1..9 → 核对角标 →「去编辑」
  publish_note.py dismiss                  # 相册位置权限→暂不使用 / AI 提示→我知道了 / 智能封面→不使用
  publish_note.py next                     # 图片编辑器「下一步」
  publish_note.py title --file title.txt   # 标题输入 + 逐字比对
  publish_note.py body --file body.txt     # 正文输入 + 逐字比对
  publish_note.py topic 桐庐美食 --auto    # 每个话题跑一次
  publish_note.py keydone                  # 收键盘（点 accessory「完成」）
  publish_note.py location "店名" --auto   # 挂门店
  publish_note.py declare                  # 内容声明 = 含有AI生成内容（不勾真探声明）
  publish_note.py form --dir dist/<x>      # 发布前整单核对
  publish_note.py publish --gate publish   # 点「发布笔记」→ 等「笔记发布成功」
  publish_note.py verify --dir dist/<x>    # 详情页核对
  publish_note.py link                     # 分享 → 复制链接 → 读剪贴板
  publish_note.py close

辅助：shot NAME / tree [--types A,B] [--all] [--region x1,y1,x2,y2] / find TEXT [--contains]
      / tap TEXT|"x,y" / probe --dump FILE（离线看某个 dump 上各定位器命中什么）

验证到哪一步（别高估）
  - 定位函数：用首跑留存的 dumpLayout（189 份）离线回放过，probe 对每个关键屏的识别见
    references/publish-ui.md。
  - 上机动作：是首跑当时调用的原样固化，脚本的完整链路还没有第二次实机验证。下次发布
    逐段跑：先加 --dry 看定位，再去掉真点，每段之后看截图。任何子命令加 --dump FILE 即离线。

坐标：dumpLayout 的 bounds 就是物理像素（屏宽 1080），不用换算。agent-device 的截图是
渲染坐标（Read 工具里还会被缩小），不能拿来当点击坐标。
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

SERIAL = os.environ.get("DPN_SERIAL", "77TYD26826028730")
DEVICE = "华为畅享 90 Plus"
BUNDLE = "com.sankuai.dianping"
SESSION = "dzp-note"
DPCTL_HOME = os.environ.get("DPCTL_HOME", "/Users/stringzhao/workspace/dpctl")
DEFAULT_WORK = "/tmp/dpctl-run/note"

sys.path.insert(0, DPCTL_HOME)
from dpctl.device import Device  # noqa: E402
from dpctl.uitree import walk, parse_bounds  # noqa: E402

EXIT_FAIL = 2
EXIT_IN_USE = 3


# ---------------------------------------------------------------- 基础：读屏 / 点击 / 输入
class Node(dict):
    def b(self):
        return self["b"]

    def wh(self):
        x1, y1, x2, y2 = self["b"]
        return x2 - x1, y2 - y1


def nodes(tree, text=None, contains=False, types=None, region=None, minw=6, minh=6):
    """按文档顺序列出节点；同 type+text+bounds 的重复节点只留一个（dump 里常有成对重复）。"""
    out, seen = [], set()
    for n in walk(tree):
        a = n.get("attributes") or {}
        if not a.get("bounds"):
            continue
        try:
            x1, y1, x2, y2 = parse_bounds(a["bounds"])
        except ValueError:
            continue
        if x2 - x1 < minw or y2 - y1 < minh:
            continue
        typ = a.get("type") or ""
        txt = (a.get("text") or "").strip()
        if types and typ not in types:
            continue
        if text is not None and (text not in txt if contains else txt != text):
            continue
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        if region and not (region[0] <= cx <= region[2] and region[1] <= cy <= region[3]):
            continue
        key = (typ, txt, (x1, y1, x2, y2))
        if key in seen:
            continue
        seen.add(key)
        out.append(Node(type=typ, text=txt, b=(x1, y1, x2, y2), c=(cx, cy),
                        clickable=a.get("clickable"), checked=a.get("checked")))
    return out


def inside(pt, box, pad=0):
    return box[0] - pad <= pt[0] <= box[2] + pad and box[1] - pad <= pt[1] <= box[3] + pad


def texts(tree):
    return [n["text"] for n in nodes(tree) if n["text"]]


class Phone:
    def __init__(self, workdir, dump_file=None, dry=False):
        self.dump_file, self.dry = dump_file, dry
        self.offline = bool(dump_file) or dry
        self.dev = None if self.offline else Device(SERIAL, workdir)
        self.shots = os.path.join(workdir, "shots")

    def dump(self):
        if self.dump_file:
            with open(self.dump_file, encoding="utf-8") as f:
                return json.load(f)
        return self.dev.dump()

    def click(self, x, y, wait=1.2):
        if self.offline:
            print(f"[dry] click ({x},{y})")
            return
        self.dev.shell(f"uitest uiInput click {x} {y}")
        time.sleep(wait)

    def type_at(self, x, y, text, wait=2.5):
        if self.offline:
            print(f"[dry] inputText ({x},{y}) {len(text)} 字")
            return
        esc = text.replace("'", "'\\''")
        self.dev.shell(f"uitest uiInput inputText {x} {y} '{esc}'", timeout=60)
        time.sleep(wait)

    def back(self, wait=1.5):
        if self.offline:
            print("[dry] keyEvent Back")
            return
        self.dev.shell("uitest uiInput keyEvent 2")
        time.sleep(wait)

    def shot(self, name):
        if self.offline:
            print(f"[dry] shot {name}")
            return None
        p = self.dev.shot(name)
        print("截图:", p)
        return p


def tap_node(p, n, what, wait=1.2):
    print(f"点「{what}」({n['c'][0]},{n['c'][1]})")
    p.click(n["c"][0], n["c"][1], wait)


def fail(msg, code=EXIT_FAIL):
    print("✗", msg)
    sys.exit(code)


def one(ns, what, allow_many=False):
    """定位结果必须唯一（或明确允许取第一个）。"""
    if not ns:
        fail(f"没找到：{what}")
    if len(ns) > 1 and not allow_many:
        for n in ns:
            print(f"  候选 ({n['c'][0]},{n['c'][1]}) {n['text']!r}")
        fail(f"「{what}」命中 {len(ns)} 个，用 --index 指定或加 --region")
    return ns[0]


def find_text(p, text, contains=False, region=None, index=None):
    ns = nodes(p.dump(), text=text, contains=contains, region=region)
    if index is not None:
        if index >= len(ns):
            fail(f"「{text}」只有 {len(ns)} 个命中，--index {index} 越界")
        return ns[index]
    return one(ns, text)


# ---------------------------------------------------------------- 选图器
PICKER_FIRST_ROW_TOP = 365  # 首跑：提示条关掉后第一行格子的 top


def picker_cells(tree, min_side=300):
    return sorted(nodes(tree, types={"GridItem"}, minw=min_side, minh=min_side),
                  key=lambda n: (n["b"][1] // 100, n["b"][0]))


def cell_tap(cell):
    x1, y1, x2, _ = cell["b"]
    return x2 - 42, y1 + 314  # 角标/复选框在格子右上：首跑 (314,679) 对格子 [0,365-356,721]


def picker_badges(tree, cells):
    """格子里的数字角标。状态栏的时钟/电量也是数字 Text，所以只认落在格子内的。"""
    return [n for n in nodes(tree, types={"Text"}) if n["text"].isdigit()
            and any(inside(n["c"], c["b"]) for c in cells)]


def cmd_pick(p, a):
    cells = picker_cells(p.dump())
    if len(cells) < a.n:
        fail(f"选图器只看到 {len(cells)} 个格子（要选 {a.n} 张）——是不是没滚到/没在选图器？")
    first = cells[:a.n]
    if abs(first[0]["b"][1] - PICKER_FIRST_ROW_TOP) > 60:
        fail(f"第一行格子的 top={first[0]['b'][1]}（首跑是 {PICKER_FIRST_ROW_TOP}）：多半是提示条还盖着，"
             f"先 `publish_note.py tap 969,419` 关掉再 pick")
    for k, cell in enumerate(first, 1):
        x, y = cell_tap(cell)
        print(f"[{k}] 格子 {cell['b']} → 点 ({x},{y})")
        p.click(x, y, wait=0.8)
    p.shot("pick_tapped")
    t = p.dump()
    bad = picker_badges(t, picker_cells(t))
    ok = True
    for k, cell in enumerate(first, 1):
        hit = [n for n in bad if n["text"] == str(k) and inside(n["c"], cell["b"])]
        state = "✓" if len(hit) == 1 else "✗"
        ok = ok and len(hit) == 1
        print(f"  {state} 角标 {k} 应在 {cell['b']}，{'在' if hit else '不在'}")
    extra = [n["text"] for n in bad if n["text"].isdigit() and int(n["text"]) > a.n]
    if extra:
        ok = False
        print("  ✗ 多选了：角标", extra)
    if not ok:
        fail("角标与点选顺序不一致——别往下走，截图核对后手动改选")
    if a.go != "none":
        tap_node(p, find_text(p, a.go, region=(0, 2100, 1080, 2406)), a.go, wait=2.5)
    print(f"✓ 选图 {a.n} 张，顺序无误")


# ---------------------------------------------------------------- 弹窗 / 编辑器
POPUPS = (
    ("申请获取你上传图片/视频的位置信息", "暂不使用"),   # 相册位置权限（不开）
    ("AI内容标识提示", "我知道了"),
    ("一键添加超好看的智能封面", "不使用"),              # 智能封面（不用，封面用 A 版原图）
)


def actionable_popup(tree):
    """标记文字和按钮都在屏幕上才算数：AI 提示弹窗的 dump 里，底下还叠着智能封面的文字但没有按钮。"""
    tx = texts(tree)
    for marker, button in POPUPS:
        if any(marker in t for t in tx) and nodes(tree, text=button):
            return marker, button
    return None


def cmd_dismiss(p, a):
    for _ in range(1 if p.offline else 4):  # 离线回放只看一屏
        t = p.dump()
        hit = actionable_popup(t)
        if not hit:
            print("✓ 没有待处理的弹窗")
            return
        tap_node(p, find_text(p, hit[1]), hit[1], wait=2)
        print(f"  关掉了：{hit[0]}")
        if p.offline:
            return
    fail("弹窗关了 4 轮还在——截图看是哪一页")


def editors(tree):
    return sorted(nodes(tree, types={"RichEditor"}, minw=300, minh=30), key=lambda n: n["b"][1])


def which_editor(tree, which):
    eds = editors(tree)
    if not eds:
        fail("屏幕上没有 RichEditor（键盘开着时标题编辑器会滚出屏幕，先收键盘）")
    if which == "title":
        cand = [e for e in eds if 800 <= e.wh()[0] <= 920]  # 标题框右侧留了字数位，宽 843
        return cand[0] if cand else eds[0]
    cand = [e for e in eds if e.wh()[0] >= 980]  # 正文框通栏，宽 984
    return cand[0] if cand else max(eds, key=lambda e: e.wh()[0] * e.wh()[1])


def read_file(path):
    with open(path, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def compare(got, want, label, prefix_ok):
    if got == want or (prefix_ok and got.startswith(want)):
        mode = "逐字一致" if got == want else f"开头一致（后面跟着 {len(got) - len(want)} 字话题）"
        print(f"✓ {label} {mode}，编辑器内 {len(got)} 字")
        return True
    for i, (x, y) in enumerate(zip(want, got)):
        if x != y:
            print(f"  第 {i} 字起不同：想要 {want[max(0, i - 8):i + 12]!r}，实际 {got[max(0, i - 8):i + 12]!r}")
            break
    else:
        print(f"  长度不同：想要 {len(want)}，实际 {len(got)}；结尾 {got[len(want) - 10:]!r}")
    print(f"✗ {label} 与稿件不一致")
    return False


def cmd_edit(p, a):
    which = a.cmd
    want = read_file(a.file)
    limit = 22 if which == "title" else 1500
    if len(want) > limit:
        fail(f"{which} {len(want)} 字，超 {limit} 上限")
    tree = p.dump()
    e = which_editor(tree, which)
    if a.check_only:
        if not compare(e["text"], want, which, prefix_ok=(which == "body" and a.after_topics)):
            fail("核对不过")
        return
    if e["text"]:
        # inputText 是在光标处插入，不会清空原内容——不提供「覆盖」，免得越输越长
        fail(f"{which} 编辑器里已经有 {len(e['text'])} 字。核对用 --check-only；要改内容就手动进编辑器改")
    x, y = e["c"][0], e["b"][1] + min(e.wh()[1] // 2, 30)
    print(f"{which} 编辑器 {e['b']} → 输入 {len(want)} 字，点 ({x},{y})")
    p.type_at(x, y, want)
    got = which_editor(p.dump(), which)["text"]
    if not compare(got, want, which, prefix_ok=(which == "body" and a.after_topics)):
        fail("输入后比对不过——重新 `--replace` 前先看截图，编辑器聚焦态别按 Back（会退出整个表单）")
    p.shot(f"{which}_typed")


def cmd_keydone(p, a):
    ns = [n for n in nodes(p.dump(), text="完成") if n.wh()[1] < 120 and n["c"][1] > 1390]
    tap_node(p, one(ns, "键盘 accessory「完成」"), "完成")
    print("✓ 键盘已收（看截图确认）")


# ---------------------------------------------------------------- 话题
def topic_candidates(tree):
    return sorted((n for n in nodes(tree) if n["text"].startswith("#") and n["b"][3] < 1250),
                  key=lambda n: n["b"][1])


def cmd_topic(p, a):
    acc = [n for n in nodes(p.dump(), text="话题") if n.wh()[1] < 100 and n["c"][1] > 1395]
    tap_node(p, one(acc, "键盘 accessory「话题」"), "话题")
    body = which_editor(p.dump(), "body")
    x, y = 1000, body["b"][3] - 25  # 点正文框底部把光标放到末尾（话题的 # 已追加在末尾）
    print(f"正文框 {body['b']} → 末尾输入 {a.keyword!r}，点 ({x},{y})")
    p.type_at(x, y, a.keyword, wait=3)
    cands = topic_candidates(p.dump())
    for i, n in enumerate(cands):
        print(f"  [{i}] ({n['c'][0]},{n['c'][1]}) {n['text']}")
    target = None
    if a.keyword.startswith("#"):
        want = a.keyword
    else:
        want = "#" + a.keyword
    exact = [n for n in cands if n["text"] == want]
    if a.pick is not None:
        target = cands[a.pick] if a.pick < len(cands) else None
    elif exact and len(exact) == 1:
        target = exact[0]
    if not target:
        print("没点任何候选：没有唯一精确匹配" if not exact else "有多个同名候选")
        p.shot("topic_candidates")
        fail("用 --pick N 手动指定（面板还开着）")
    tap_node(p, target, target["text"])
    got = which_editor(p.dump(), "body")["text"]
    if want not in got:
        fail(f"点完候选后正文里找不到 {want}：{got[-40:]!r}")
    print(f"✓ 话题 {want} 已加，正文末尾：{got[-40:]!r}")


# ---------------------------------------------------------------- 门店
TAG_TEXTS = {"全部", "出片点", "野趣点", "市集", "没有更多了"}


def row_action(tree, label, span=30):
    """表单里「xxx信息 · 去添加/去编辑/已添加」同一行的动作文字。"""
    lab = [n for n in nodes(tree, text=label)]
    if not lab:
        return None, None
    lab = lab[0]
    act = [n for n in nodes(tree) if n["text"] in ("去添加", "去编辑", "已添加")
           and abs(n["c"][1] - lab["c"][1]) < span and n["c"][0] > lab["c"][0]]
    return lab, (act[0] if act else None)


def in_location_search(tree):
    """地点搜索态：顶部有那个宽搜索框（TextInput 在 y<250）。"""
    return any(n["b"][1] < 250 and n.wh()[0] > 400 for n in nodes(tree, types={"TextInput"}, minw=30, minh=30))


def location_results(tree):
    """搜索结果里的门店行：左侧起的名称 + 紧跟其下的地址（地址行自身不算一行）。"""
    if not in_location_search(tree):
        return []
    ns = sorted((n for n in nodes(tree, types={"Text"}) if 380 < n["c"][1] < 1300), key=lambda n: n["c"][1])
    rows, name = [], None
    for n in ns:
        if n["text"] in TAG_TEXTS:
            continue
        if name is not None and 0 < n["c"][1] - name["c"][1] < 90:
            # 名称下 90px 内：左起的是地址（和右侧的距离同一行），都不另算一行
            if n["b"][0] <= 200 and not rows[-1][1]:
                rows[-1] = (rows[-1][0], n["text"])
            continue
        if n["b"][0] > 70 or n["text"].startswith("没找到"):
            continue
        rows.append((n, ""))
        name = n
    return rows


def cmd_location(p, a):
    tree = p.dump()
    lab, act = row_action(tree, "地点信息")
    if not lab:
        fail("没看到「地点信息」这一行（要先收键盘，让表单回到整页状态）")
    if act and act["text"] == "去编辑" and not a.replace:
        fail("已经挂了门店（按钮是「去编辑」）——要换加 --replace")
    tap_node(p, act or lab, act["text"] if act else "地点信息", wait=2)
    tap_node(p, find_text(p, "搜索地点"), "搜索地点", wait=1.5)
    box = one(nodes(p.dump(), types={"TextInput"}, region=(0, 0, 1080, 400)), "地点搜索框")
    print(f"搜索框 {box['b']} → 输入 {a.name!r}")
    p.type_at(box["c"][0], box["c"][1], a.name, wait=3.5)
    p.shot("location_results")
    rows = location_results(p.dump())
    for i, (n, addr) in enumerate(rows):
        print(f"  [{i}] ({n['c'][0]},{n['c'][1]}) {n['text']} ｜ {addr}")
    if not rows:
        fail("搜索没有结果——店名要和 App 里一字不差（简繁/括号），先去店页抄")
    if a.pick is not None:
        target = rows[a.pick][0] if a.pick < len(rows) else None
    else:
        exact = [n for n, _ in rows if n["text"] == a.name]
        target = exact[0] if len(exact) == 1 else None
    if not target:
        print("没点：没有唯一精确匹配" if a.pick is None else "--pick 越界")
        p.shot("location_candidates")
        fail("用 --pick N 指定（结果列表还开着）。同名多店时按地址选：出片点条目名后带「-书法墙」这类后缀")
    tap_node(p, target, target["text"], wait=2.5)
    lab, act = row_action(p.dump(), "地点信息")
    attached = nodes(p.dump(), text=a.name)
    if not (act and act["text"] == "去编辑" and attached and 0 < attached[0]["c"][1] - lab["c"][1] < 350):
        fail("回到表单后没看到门店卡片（店名 + 去编辑）——截图核对")
    print(f"✓ 已挂门店：{attached[0]['text']}")
    p.shot("location_added")


# ---------------------------------------------------------------- 内容声明
DECLARATION = "含有AI生成内容"   # 笔记文案由 AI 起草；《人工智能生成合成内容标识办法》要求主动声明


def decl_rows(tree):
    """声明面板的六个单选项：整行是一个可点 Stack，右侧 (970,y) 的小 Stack 是单选钮。"""
    out = []
    for n in nodes(tree, types={"Text"}):
        if 380 <= n["c"][0] <= 620 and 370 <= n["c"][1] <= 1200 and n["text"] not in ("作者自主声明", "单选"):
            out.append(n)
    return out


def cmd_declare(p, a):
    tree = p.dump()
    lab, act = row_action(tree, "内容声明")
    if not lab:
        fail("没看到「内容声明」这一行（先收键盘）")
    print(f"当前：内容声明 · {act['text'] if act else '（没有动作文字）'}")
    tap_node(p, act or lab, act["text"] if act else "内容声明", wait=2)
    tree = p.dump()
    if "作者自主声明" not in texts(tree):
        fail("没打开内容声明面板")
    rows = decl_rows(tree)
    target = one([n for n in rows if n["text"] == DECLARATION], DECLARATION)
    x, y = target["b"][2] + 57, target["c"][1]  # 单选钮在行右侧：首跑 (970,410)，行右缘 913
    print(f"点单选「{DECLARATION}」({x},{y})")
    p.click(x, y)
    tree = p.dump()
    dots = nodes(tree, types={"Image"}, region=(900, 360, 1032, 1250), minw=10, minh=10)
    picked = [n["text"] for n in decl_rows(tree) if any(abs(d["c"][1] - n["c"][1]) < 12 for d in dots)]
    print(f"单选结果：{picked or '没有任何一项'}（选中项右侧会出现一个小 Image 点）")
    real_visit = [n for n in nodes(tree, region=(700, 1290, 1080, 1370)) if n["type"] not in ("Stack", "ListItem", "List")]
    print(f"真探声明行右侧的节点：{[(n['type'], n['text']) for n in real_visit] or '无（= 没勾）'}")
    p.shot("declaration")
    if picked != [DECLARATION] or real_visit:
        fail("声明状态不对——只看截图确认，不要点确认")
    if a.no_confirm:
        print("面板还开着（--no-confirm）")
        return
    tap_node(p, find_text(p, "确认", region=(0, 2100, 1080, 2406)), "确认", wait=2)
    _, act = row_action(p.dump(), "内容声明")
    if not act or act["text"] != "已添加":
        fail("回到表单后内容声明不是「已添加」")
    print("✓ 内容声明：已添加（含有AI生成内容；未勾真探声明）")


# ---------------------------------------------------------------- 发布前核对 / 发布
def cmd_form(p, a):
    tree = p.dump()
    if "存草稿" not in texts(tree):
        fail("不在发笔记表单（没有「存草稿」按钮）")
    ok = True
    if a.dir:
        d = a.dir
        note = parse_note(os.path.join(d, "note.md"))
        ok &= compare(which_editor(tree, "title")["text"], note["标题"], "标题", prefix_ok=False)
        ok &= compare(which_editor(tree, "body")["text"], note["正文"], "正文", prefix_ok=True)
        topics = note["标签"].split()
        got = which_editor(tree, "body")["text"]
        miss = [t for t in topics if t not in got]
        print(("✓" if not miss else "✗"), "话题", [t for t in topics], ("都在" if not miss else f"缺 {miss}"))
        ok &= not miss
        if a.store:
            hit = [n for n in nodes(tree, text=a.store)]
            print(("✓" if hit else "✗"), "门店卡片", f"({hit[0]['c'][0]},{hit[0]['c'][1]})" if hit else "没看到")
            ok &= bool(hit)
    _, act = row_action(tree, "地点信息")
    print(("✓" if act and act["text"] == "去编辑" else ("✗" if a.store else "·")), "地点信息 ·", act["text"] if act else "无")
    ok &= bool(act and act["text"] == "去编辑") if a.store else True
    _, act = row_action(tree, "内容声明")
    print(("✓" if act and act["text"] == "已添加" else "✗"), "内容声明 ·", act["text"] if act else "无")
    ok &= bool(act and act["text"] == "已添加")
    pub = [n for n in nodes(tree, text="发布笔记")]
    print(("✓" if pub else "✗"), "底部「发布笔记」", f"({pub[0]['c'][0]},{pub[0]['c'][1]})" if pub else "没看到")
    ok &= bool(pub)
    p.shot("form_final")
    if not ok:
        fail("表单核对没过，不发布")
    print("✓ 表单核对通过")


def cmd_export(a):
    """把 note.md 的标题/正文导出成纯文本，给 title/body 的 --file 用。不碰设备。"""
    note = parse_note(os.path.join(a.dir, "note.md"))
    os.makedirs(a.work, exist_ok=True)
    for key, name in (("标题", "title.txt"), ("正文", "body.txt")):
        path = os.path.join(a.work, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(note[key])  # 不带结尾换行，和首跑实际输入的文件一致
        print(f"{name}: {len(note[key])} 字 → {path}")
    print("话题:", " ".join(note["标签"].split()))


def parse_note(path):
    sections, cur = {}, None
    for line in open(path, encoding="utf-8"):
        if line.startswith("# ") and line.strip() in ("# 标题", "# 封面文字", "# 正文", "# 标签"):
            cur = line.strip()[2:]
            sections[cur] = []
            continue
        if cur:
            sections[cur].append(line.rstrip("\n"))
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def cmd_publish(p, a):
    if a.gate != "publish":
        fail("没加 --gate publish（防误触：这条会真的发出去）")
    tree = p.dump()
    btn = [n for n in nodes(tree, text="发布笔记") if n["c"][1] > 2100]
    tap_node(p, one(btn, "底部「发布笔记」"), "发布笔记", wait=3)
    t0 = time.time()
    while time.time() - t0 < 60:
        tree = p.dump()
        if "笔记发布成功" in texts(tree):
            break
        time.sleep(2)
    else:
        p.shot("publish_stuck")
        fail("点发布 60 秒后没看到「笔记发布成功」——截图看是不是弹了别的确认框")
    print("发布时间:", time.strftime("%Y-%m-%d %H:%M:%S"))
    print_success(tree)
    p.shot("publish_success")


def print_success(tree):
    for t in texts(tree):
        if any(k in t for k in ("发布成功", "升级", "审核", "笔记(", "得分", "发布1篇")):
            print("  ", t)


def cmd_success(p, a):
    tree = p.dump()
    if "笔记发布成功" not in texts(tree):
        fail("当前页没有「笔记发布成功」")
    print_success(tree)


# ---------------------------------------------------------------- 发布后核对 / 链接
def cmd_verify(p, a):
    if not a.dir:
        fail("--dir 必填（拿 note.md 比对）")
    note = parse_note(os.path.join(a.dir, "note.md"))
    meta = json.load(open(os.path.join(a.dir, "preview.json"), encoding="utf-8"))
    tree = p.dump()
    body = max((n for n in nodes(tree, types={"Text"}) if len(n["text"]) > 80), key=lambda n: len(n["text"]), default=None)
    ok = True
    if body:
        ok &= compare(body["text"], note["正文"], "详情页正文", prefix_ok=True)
        got = body["text"]
        miss = [t for t in note["标签"].split() if t not in got]
        print(("✓" if not miss else "✗"), "话题", "都在正文末尾（蓝色内嵌）" if not miss else f"缺 {miss}")
        ok &= not miss
    else:
        print("✗ 屏幕上没有长正文——往下滚一屏再 verify")
        ok = False
    store = meta.get("store_name")
    hit = [n for n in nodes(tree, text=store)] if store else []
    print(("✓" if hit else "✗"), "门店卡", store or "", "在" if hit else "没看到（可能要再滚一屏）")
    ok &= bool(hit)
    decl = [n for n in nodes(tree, contains=True, text="作者声明")]
    print(("✓" if decl else "✗"), "作者声明", decl[0]["text"] if decl else "没看到")
    ok &= bool(decl)
    for n in nodes(tree, contains=True, text="浏览"):
        print("  ", n["text"])
    p.shot("verify_detail")
    if not ok:
        fail("详情页核对没全过——多半是还要再滚一屏，滚完重跑 verify")
    print("✓ 详情页核对通过")


SHARE_ICON = (903, 174)      # 详情页右上分享（图标，树里没有文字）
PROFILE_TABS = ("动态", "评价", "笔记")  # 个人主页 tab 行；右侧「搜索」是文字节点，滚上去后在 (989,1104)
LINK_RE = re.compile(r"https?://m\.dianping\.com/feeddetail/(\d+)")


def read_clip_link(tree):
    """键盘上方的「来自剪贴板」条：来自剪贴板 Text 的正下方那条就是剪贴板内容。"""
    bar = [n for n in nodes(tree, text="来自剪贴板")]
    if not bar:
        return None
    y = bar[0]["b"][3]
    below = [n for n in nodes(tree, types={"Text"}) if 0 < n["b"][1] - y < 80 and n["b"][2] - n["b"][0] > 500]
    for n in below:
        m = LINK_RE.search(n["text"])
        if m:
            return m.group(0), m.group(1)
    return None


def on_profile(tree):
    return all(t in texts(tree) for t in PROFILE_TABS)


def cmd_link(p, a):
    tree = p.dump()
    if not nodes(tree, contains=True, text="作者声明") and "相关推荐" not in texts(tree):
        print("警告：当前页不像笔记详情页")
    p.click(*SHARE_ICON, wait=2)
    if "复制链接" not in texts(p.dump()):
        p.shot("link_no_share")
        fail("点了分享图标 (903,174) 没出分享面板——坐标漂了，截图找图标")
    tap_node(p, find_text(p, "复制链接"), "复制链接", wait=2)
    if "复制链接" in texts(p.dump()):
        p.back()
    if not on_profile(p.dump()):
        # 详情页底栏是 赞/藏/评，没有首页 tab——只能 Back 回个人主页（首跑就是这样回的）
        p.back()
    search = one([n for n in nodes(p.dump(), text="搜索") if n["c"][0] > 900], "个人主页 tab 行的「搜索」")
    tap_node(p, search, "搜索", wait=2)
    box = nodes(p.dump(), types={"TextInput"}, region=(0, 100, 1080, 260))
    if not box or "取消" not in texts(p.dump()):
        p.shot("link_no_search")
        fail("搜索框没打开——截图看个人主页")
    got = read_clip_link(p.dump())
    if not got:
        p.shot("link_no_clip")
        fail("键盘上没读到剪贴板条——截图看")
    url, nid = got
    print("笔记链接:", url)
    print("笔记 ID:", nid)
    tap_node(p, find_text(p, "取消", region=(0, 100, 1080, 260)), "取消")
    return url


# ---------------------------------------------------------------- 推图 / 占用 / 通用
def cmd_push(p, a):
    d = a.dir
    meta = json.load(open(os.path.join(d, "preview.json"), encoding="utf-8"))
    order = a.order.split(",") if a.order else meta["gallery"]
    srcs = [os.path.join(d, "img", g + ".jpg") for g in order]
    missing = [s for s in srcs if not os.path.exists(s)]
    if missing:
        fail("缺图: " + ", ".join(missing))
    tag = a.prefix or "dpn" + time.strftime("%m%d")
    out = os.path.join(a.work, "push")
    os.makedirs(out, exist_ok=True)
    copies = [os.path.join(out, f"{tag}_{i + 1:02d}.jpg") for i in range(len(srcs))]
    rev = list(reversed(copies))
    print("推入顺序（先推的在相册里更旧；最后推的第 1 张 = 封面 = 选图器第一格）：")
    for i, (g, c) in enumerate(zip(order, copies), 1):
        print(f"  {i}. {g} → {os.path.basename(c)}")
    if p.offline:
        print("[dry] 不推图")
        return
    for s, c in zip(srcs, copies):
        shutil.copyfile(s, c)
    from dpctl.imgsave import img_save_many, _mediatool_query
    img_save_many(p.dev, rev, force=True, gap=0.6)
    for c in copies:
        uri = _mediatool_query(p.dev, os.path.basename(c))
        if not uri:
            fail(f"{os.path.basename(c)} 推完在媒体库里查不到")
    print(f"✓ {len(copies)} 张都已入相册（相机），封面 {os.path.basename(copies[0])} 时间戳最新")
    print("  推进去的图会留在手机「相机」相册里，不自动删")


def agent(*args):
    r = subprocess.run(["agent-device", *args, "--device", DEVICE, "--platform", "harmonyos"],
                       capture_output=True, text=True, timeout=90)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def cmd_open(p, a):
    rc, out = agent("open", BUNDLE, "--session", SESSION)
    print(out.strip())
    if rc != 0 or "DEVICE_IN_USE" in out or "Opened" not in out:
        fail("设备被占用或没打开成功——停，不强占（用户或别的会话在用）", EXIT_IN_USE)
    print("✓ 会话 dzp-note 已占用，设备空闲")


def cmd_close(p, a):
    rc, out = agent("close", "--session", SESSION)
    print(out.strip())
    print("✓ 会话已关" if rc == 0 else f"关闭返回 {rc}")


def cmd_tree(p, a):
    ns = nodes(p.dump(), types=set(a.types.split(",")) - {""} if a.types else None,
               region=tuple(int(v) for v in a.region.split(",")) if a.region else None)
    if not a.all:
        ns = [n for n in ns if n["text"]]
    ns.sort(key=lambda n: (n["c"][1], n["c"][0]))
    for n in ns[:a.maxn]:
        print(f"c=({n['c'][0]},{n['c'][1]}) [{n['b'][0]},{n['b'][1]}-{n['b'][2]},{n['b'][3]}] "
              f"{n['type']:<14} clk={n['clickable']} {n['text'][:70]!r}")
    print(f"-- {len(ns)} 个节点")


def cmd_tap(p, a):
    if "," in a.target:
        x, y = (int(v) for v in a.target.split(","))
        print(f"按坐标点 ({x},{y})（记下来的坐标，页面变了会漂——点完看截图）")
        p.click(x, y)
    else:
        tap_node(p, find_text(p, a.target, contains=a.contains, region=None, index=a.index), a.target)
    p.shot("after_tap")


def cmd_probe(p, a):
    """离线看一个 dump 被哪些屏识别、各定位器命中什么。"""
    t = p.dump()
    tx = set(texts(t))
    print(f"文本节点 {sum(1 for n in nodes(t) if n['text'])} 个")
    if picker_cells(t):
        cells = picker_cells(t)
        print(f"[选图器] 格子 {len(cells)} 个，首格 {cells[0]['b']}；角标 {[(n['text'], n['c']) for n in picker_badges(t, cells)]}"
              f"；{'提示条可能盖着' if abs(cells[0]['b'][1] - PICKER_FIRST_ROW_TOP) > 60 else '首行位置正常'}")
    if actionable_popup(t):
        marker, button = actionable_popup(t)
        print(f"[弹窗] {marker} → 点「{button}」{nodes(t, text=button)[0]['c']}")
    if "下一步" in tx:
        print(f"[图片编辑器] 下一步 {nodes(t, text='下一步')[0]['c']}")
    if "存草稿" in tx:
        eds = editors(t)
        for which in ("title", "body"):
            if eds:
                e = which_editor(t, which)
                print(f"[表单] {which} 编辑器 {e['b']} {len(e['text'])} 字")
        acc = [n for n in nodes(t, text="完成") if n.wh()[1] < 120 and n["c"][1] > 1390]
        print(f"[表单] 键盘 accessory「完成」{acc[0]['c'] if acc else '没有（键盘已收）'}")
        for label in ("地点信息", "商品信息", "内容声明"):
            lab, act = row_action(t, label)
            if lab:
                print(f"[表单] {label} · {act['text'] if act else '无动作文字'}")
        pub = nodes(t, text="发布笔记")
        print(f"[表单] 发布笔记 {pub[0]['c'] if pub else '没有'}")
    if nodes(t, text="推荐话题") or nodes(t, text="有奖话题"):
        print(f"[话题面板] 候选 {[(n['text'], n['c']) for n in topic_candidates(t)]}")
    if "搜索地点" in tx:
        print(f"[地点选择] 搜索地点 {nodes(t, text='搜索地点')[0]['c']}")
    if location_results(t):
        for i, (n, addr) in enumerate(location_results(t)):
            print(f"[地点结果] [{i}] {n['c']} {n['text']} ｜ {addr}")
    if "作者自主声明" in tx:
        dots = nodes(t, types={"Image"}, region=(900, 360, 1032, 1250), minw=10, minh=10)
        for n in decl_rows(t):
            print(f"[声明] {n['c']} {n['text']} {'● 已选' if any(abs(d['c'][1] - n['c'][1]) < 12 for d in dots) else '○'}")
    if "笔记发布成功" in tx:
        print("[成功页]")
        print_success(t)
    if "相关推荐" in tx:
        print(f"[详情页] {'有' if nodes(t, contains=True, text='作者声明') else '没有'}作者声明行；"
              f"门店卡 {[n['text'] for n in nodes(t, types={'Text'}) if n['b'][2] - n['b'][0] > 400 and 1500 < n['c'][1] < 1700 and '·' in n['text']]}")
    if "复制链接" in tx:
        print(f"[分享面板] 复制链接 {nodes(t, text='复制链接')[0]['c']}")
    if read_clip_link(t):
        print(f"[剪贴板] {read_clip_link(t)}")
    if "笔记数据" in tx:
        print("[···菜单] 置顶 / 编辑 / 隐私设置 / 删除 / 笔记数据 / 回到首页")
    if on_profile(t):
        print(f"[个人主页] tab 行 动态/评价/笔记，「搜索」{nodes(t, text='搜索')[0]['c']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--dump", help="离线：用这份 dumpLayout 代替读屏（动作只打印不执行）")
    ap.add_argument("--dry", action="store_true", help="只定位和打印，不点不输")
    # 同三个开关也挂在子命令上，写在子命令前后都行；SUPPRESS 保证不覆盖主解析器已解析到的值
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--work", default=argparse.SUPPRESS)
    common.add_argument("--dump", default=argparse.SUPPRESS)
    common.add_argument("--dry", action="store_true", default=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("open", parents=[common])
    sub.add_parser("close", parents=[common])
    s = sub.add_parser("export", parents=[common], help="note.md → title.txt / body.txt（不碰设备）")
    s.add_argument("--dir", required=True)
    s = sub.add_parser("shot", parents=[common]); s.add_argument("name")
    s = sub.add_parser("tree", parents=[common]); s.add_argument("--types", default=""); s.add_argument("--all", action="store_true")
    s.add_argument("--region"); s.add_argument("--maxn", type=int, default=80)
    s = sub.add_parser("find", parents=[common]); s.add_argument("text"); s.add_argument("--contains", action="store_true")
    s.add_argument("--region"); s.add_argument("--index", type=int)
    s = sub.add_parser("tap", parents=[common]); s.add_argument("target", help="文本 或 x,y"); s.add_argument("--contains", action="store_true")
    s.add_argument("--index", type=int)
    s = sub.add_parser("probe", parents=[common])

    s = sub.add_parser("push", parents=[common]); s.add_argument("--dir", required=True)
    s.add_argument("--order", help="逗号分隔的图名，默认用 preview.json 的 gallery"); s.add_argument("--prefix")
    s = sub.add_parser("pick", parents=[common]); s.add_argument("--n", type=int, required=True)
    s.add_argument("--go", default="去编辑", choices=["去编辑", "去发布", "none"])
    sub.add_parser("dismiss", parents=[common])
    s = sub.add_parser("next", parents=[common], help="图片编辑器「下一步」")
    for name in ("title", "body"):
        s = sub.add_parser(name, parents=[common]); s.add_argument("--file", required=True)
        s.add_argument("--check-only", action="store_true", help="只比对不输入")
        s.add_argument("--after-topics", action="store_true", help="正文后面已经跟了话题，只比开头")
    sub.add_parser("keydone", parents=[common])
    s = sub.add_parser("topic", parents=[common]); s.add_argument("keyword"); s.add_argument("--pick", type=int)
    s = sub.add_parser("location", parents=[common]); s.add_argument("name"); s.add_argument("--pick", type=int)
    s.add_argument("--replace", action="store_true")
    s = sub.add_parser("declare", parents=[common]); s.add_argument("--no-confirm", action="store_true")
    s = sub.add_parser("form", parents=[common]); s.add_argument("--dir"); s.add_argument("--store")
    s = sub.add_parser("publish", parents=[common]); s.add_argument("--gate", default="")
    sub.add_parser("success", parents=[common])
    s = sub.add_parser("verify", parents=[common]); s.add_argument("--dir", required=True)
    sub.add_parser("link", parents=[common])

    a = ap.parse_args()
    if a.cmd == "export":  # 不读屏：别为了它去连设备
        cmd_export(a)
        return
    if not a.dump and not a.dry and a.cmd not in ("open", "close"):
        # dpctl 的 Device 一建连就会往设备发 hdc 命令；占用检查（open）必须排在它前面
        print("提示：还没跑 `publish_note.py open` 做占用检查——先跑它，DEVICE_IN_USE 就停")
    p = Phone(a.work, dump_file=a.dump, dry=a.dry)
    handlers = dict(open=cmd_open, close=cmd_close, tree=cmd_tree, find=lambda p, a: print(
        [n for n in nodes(p.dump(), text=a.text, contains=a.contains,
                         region=tuple(int(v) for v in a.region.split(",")) if a.region else None)]),
        tap=cmd_tap, probe=cmd_probe, push=cmd_push, pick=cmd_pick, dismiss=cmd_dismiss,
        title=cmd_edit, body=cmd_edit, keydone=cmd_keydone, topic=cmd_topic, location=cmd_location,
        declare=cmd_declare, form=cmd_form, publish=cmd_publish, success=lambda p, a: cmd_success(p, a),
        verify=cmd_verify, link=cmd_link,
        next=lambda p, a: tap_node(p, find_text(p, "下一步", region=(0, 0, 1080, 300)), "下一步", wait=2.5),
        shot=lambda p, a: p.shot(a.name))
    handlers[a.cmd](p, a)


if __name__ == "__main__":
    main()
