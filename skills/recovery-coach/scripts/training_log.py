#!/usr/bin/env python3
"""训练口述记录：跑后三项（RPE / 腿感 / 疼痛）+ 跑姿焦点，一行一次，落进 training-log.md 的表格。

为什么要结构化：主观感受对训练负荷比手表更敏感（PMID 26423706），但散文体的笔录
没法和手表数据并排看，也没法跨周比较。表里一行一次，running_view.py 按日期把
口述并到手表那次跑的旁边；没戴表的日子照样有一行。

用法：
  training_log.py add --date 2026-12-15 --type 跑步 --duration 30 --distance 3.0 \
      --rpe 3 --legs 轻松 --pain 0 --focus 步频 --note "全程能说整句"
  training_log.py show [--last 5]
  training_log.py row 2026-12-15            # 给 running_view 用的合并接口（也可是模块调用）

数字一律标「自述」，等手表数据到了再核；他亲口的纠正优先于任何已落档数字。
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

LOCAL_TZ = datetime.now().astimezone().tzinfo
DEFAULT_LOG = Path("~/workspace/recovery-coach/training-log.md")
COLUMNS = ["date", "type", "duration", "distance", "rpe", "legs", "pain", "focus", "note"]
TABLE_HEADER = "| 日期 | 类型 | 时长 | 距离 | RPE | 腿感 | 疼痛 | 跑姿焦点 | 备注 |"
TABLE_SEPARATOR = "|---|---|---|---|---|---|---|---|---|"
LEGACY_HEADING = "## 旧记录（散文体，2026-12-15 之前）"
EMPTY = "—"

TEMPLATE = """# 训练记录

> 他练完口述的，一行一次，追加在表尾。手表核距离配速，他的口述核感受。
> RPE 1–10（10 = 极限）；腿感：轻松 / 正常 / 沉 / 酸 / 僵（带位置更好）；疼痛 0–10 + 位置，没有就 0。
> 用 `training_log.py add …` 写入，不手改表格。

## 口述记录

""" + TABLE_HEADER + "\n" + TABLE_SEPARATOR + "\n"


def _is_table_line(text: str) -> bool:
    return text.strip().startswith("|")


def _is_separator(text: str) -> bool:
    return set(text.strip()) <= set("|-: ")


def parse_rows(text: str) -> list[dict]:
    """解析口述表里的所有行（旧体散文行不在表里，交给调用方另外处理）。"""
    rows: list[dict] = []
    in_table = False
    for raw in text.splitlines():
        line = raw.strip()
        if not in_table:
            if line.startswith("| 日期 |"):
                in_table = True
            continue
        if not _is_table_line(line):
            break
        if _is_separator(line):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        cells = ["" if cell == EMPTY else cell for cell in cells]  # 表里的「—」就是没填
        cells += [""] * (len(COLUMNS) - len(cells))
        rows.append(dict(zip(COLUMNS, cells)))
    return rows


def legacy_lines(text: str) -> list[str]:
    """表外的散文记录行（旧格式或他随口记的）。"""
    lines: list[str] = []
    in_table = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("| 日期 |"):
            in_table = True
            continue
        if in_table:
            if _is_table_line(line):
                continue
            in_table = False
        if line.startswith("- "):
            lines.append(line)
    return lines


def format_row(row: dict) -> str:
    cells = [str(row.get(col, "") or "").strip() or EMPTY for col in COLUMNS]
    return "| " + " | ".join(cells) + " |"


def add_row(path: Path, row: dict) -> str:
    """把一行追加到口述表尾；文件不存在就按模板新建；没有表就新建一节。"""
    path = path.expanduser()
    line = format_row(row)
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        text = TEMPLATE
    else:
        text = path.read_text(encoding="utf-8")
    lines = text.splitlines()

    header_idx = next((i for i, item in enumerate(lines) if item.strip().startswith("| 日期 |")), None)
    if header_idx is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(["", "## 口述记录", "", TABLE_HEADER, TABLE_SEPARATOR, line])
    else:
        last = header_idx
        for i in range(header_idx + 1, len(lines)):
            if _is_table_line(lines[i]):
                last = i
            else:
                break
        existing = lines[header_idx + 1 : last + 1]
        if line in existing:
            return line  # 原样重复的行不重复写
        lines.insert(last + 1, line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return line


def rows_for_day(rows: list[dict], day: date) -> list[dict]:
    key = day.isoformat()
    return [row for row in rows if row.get("date", "").strip() == key]


def compact(row: dict) -> str:
    """给 running_view 用的一格口述：RPE3·轻松·痛0·步频。全是空就返回空串。"""
    rpe = (row.get("rpe") or "").strip()
    legs = (row.get("legs") or "").strip()
    pain = (row.get("pain") or "").strip()
    where = (row.get("pain_where") or "").strip()
    focus = (row.get("focus") or "").strip()
    parts: list[str] = []
    if rpe:
        parts.append(f"RPE{rpe}")
    if legs:
        parts.append(legs)
    if pain:
        parts.append(f"痛{pain}{where}")
    if focus:
        parts.append(f"焦点:{focus}")
    return "·".join(parts)


def _parse_int(text: str | None, low: int, high: int, label: str) -> str:
    if text is None or text == "":
        return ""
    try:
        value = int(text)
    except ValueError as exc:
        raise SystemExit(f"{label} 要是 {low}–{high} 的整数，收到：{text}") from exc
    if not low <= value <= high:
        raise SystemExit(f"{label} 要在 {low}–{high} 之间，收到：{value}")
    return str(value)


def _parse_duration(text: str | None) -> str:
    if not text:
        return ""
    cleaned = text.replace("′", "").replace("min", "").strip()
    try:
        return f"{int(float(cleaned))}′"
    except ValueError as exc:
        raise SystemExit(f"时长按分钟给整数，收到：{text}") from exc


def _parse_distance(text: str | None) -> str:
    if not text:
        return ""
    cleaned = text.lower().replace("km", "").replace("公里", "").strip()
    try:
        return f"{float(cleaned):.2f}km"
    except ValueError as exc:
        raise SystemExit(f"距离按公里给数字，收到：{text}") from exc


def _parse_date(text: str | None) -> str:
    if not text:
        return date.today().isoformat()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise SystemExit(f"日期用 YYYY-MM-DD，收到：{text}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="训练口述记录：跑后 RPE / 腿感 / 疼痛 + 跑姿焦点，一行一次写进 training-log.md")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="追加一行")
    add.add_argument("--date", help="YYYY-MM-DD，默认今天")
    add.add_argument("--type", default="跑步", help="跑步 / 力量 / 走 / 其他（默认 跑步）")
    add.add_argument("--duration", help="分钟，如 30")
    add.add_argument("--distance", help="公里，如 3.5")
    add.add_argument("--rpe", help="1–10 主观强度")
    add.add_argument("--legs", help="腿感：轻松 / 正常 / 沉 / 酸 / 僵（可带位置）")
    add.add_argument("--pain", help="0–10 疼痛，没有给 0")
    add.add_argument("--pain-where", dest="pain_where", help="疼痛位置，如 左膝外侧")
    add.add_argument("--focus", help="这次跑姿/技术焦点，如 步频、落地轻")
    add.add_argument("--note", help="其他想记的，用他的话")
    add.add_argument("--log", type=Path, default=DEFAULT_LOG, help="记录文件")

    show = sub.add_parser("show", help="看最近的记录")
    show.add_argument("--last", type=int, default=8)
    show.add_argument("--log", type=Path, default=DEFAULT_LOG)

    row_cmd = sub.add_parser("row", help="打印某天的口述（给 running_view 用）")
    row_cmd.add_argument("day", help="YYYY-MM-DD")
    row_cmd.add_argument("--log", type=Path, default=DEFAULT_LOG)

    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    if args.command == "add":
        row = {
            "date": _parse_date(args.date),
            "type": (args.type or "").strip() or "跑步",
            "duration": _parse_duration(args.duration),
            "distance": _parse_distance(args.distance),
            "rpe": _parse_int(args.rpe, 1, 10, "RPE"),
            "legs": (args.legs or "").strip(),
            "pain": _parse_int(args.pain, 0, 10, "疼痛"),
            "pain_where": (args.pain_where or "").strip(),
            "focus": (args.focus or "").strip(),
            "note": (args.note or "").strip(),
        }
        # 表里「疼痛」一格合并数值和位置：3 左膝外侧
        if row["pain_where"]:
            row["pain"] = f"{row['pain']} {row['pain_where']}".strip()
        line = add_row(args.log, row)
        print(f"已记：{line}")
        return 0

    path = args.log.expanduser()
    if not path.is_file():
        print("训练记录还没有文件。")
        return 0
    text = path.read_text(encoding="utf-8")
    rows = parse_rows(text)
    if args.command == "show":
        if not rows:
            print("口述表还是空的。")
        for row in rows[-args.last :]:
            print(format_row(row))
        return 0
    if args.command == "row":
        try:
            day = date.fromisoformat(args.day)
        except ValueError as exc:
            raise SystemExit(f"日期用 YYYY-MM-DD，收到：{args.day}") from exc
        for row in rows_for_day(rows, day):
            print(compact(row))
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
