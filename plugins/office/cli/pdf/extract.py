# @Author: Himmeltala
# @Date: 2026-12-08 13:39:33
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-08 13:39:33
# @FilePath: \plugins\office\cli\pdf\extract.py
# @Description: 按页顺序把 PDF 抽取为 Markdown，保留页码、标题与表格。

from __future__ import annotations

import re
import statistics

import pdfplumber

import common

NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+){0,2})[.\s]")
CHAPTER_HEADING = re.compile(r"^第[一二三四五六七八九十百零〇]+[章节]")
HEADING_MAX_LENGTH = 60


def _center_inside(obj: dict, bbox: tuple) -> bool:
    """判断对象中心点是否落在表格区域内。"""
    center_x = (obj["x0"] + obj["x1"]) / 2
    center_y = (obj["top"] + obj["bottom"]) / 2
    x0, top, x1, bottom = bbox
    return x0 <= center_x <= x1 and top <= center_y <= bottom


def _join_words(words: list) -> str:
    """按字符间距拼接一行内已排序的词。"""
    parts = []
    previous = None
    for word in words:
        if previous is not None and word["x0"] - previous["x1"] > 1:
            parts.append(" ")
        parts.append(word["text"])
        previous = word
    return "".join(parts).strip()


def _group_lines(words: list) -> list:
    """把同一纵向位置的字词归并为行，并按从上到下排序。"""
    lines = []
    for word in sorted(words, key=lambda item: (item["top"], item["x0"])):
        if lines and abs(word["top"] - lines[-1]["top"]) <= 2:
            lines[-1]["words"].append(word)
        else:
            lines.append({"top": word["top"], "words": [word]})
    result = []
    for line in lines:
        line["words"].sort(key=lambda item: item["x0"])
        result.append({
            "top": line["top"],
            "text": _join_words(line["words"]),
            "size": max(round(word.get("size", 0), 1) for word in line["words"]),
        })
    return result


def _body_size(words: list) -> float:
    """取页面字号中位数作为正文参照字号。"""
    if not words:
        return 0
    return statistics.median(word.get("size", 0) for word in words)


def _heading_level(text: str, size: float, body_size: float) -> int:
    """按编号或字号推断标题层级，无法判断时返回 0。"""
    if not text or len(text) > HEADING_MAX_LENGTH:
        return 0
    if CHAPTER_HEADING.match(text):
        return 1
    match = NUMBERED_HEADING.match(text)
    if match:
        return min(match.group(1).count(".") + 1, 3)
    # 带冒号的行多为字段标签，不按字号判标题
    if "：" in text or ":" in text:
        return 0
    if body_size and size >= body_size * 1.4:
        if size >= body_size * 1.8:
            return 1
        if size >= body_size * 1.5:
            return 2
        return 3
    return 0


def _dedupe_text(text: str) -> str:
    """合并整串重复绘制的字符，如「介绍」被画成「介介绍绍」。"""
    if len(text) >= 2 and len(text) % 2 == 0 and text[0::2] == text[1::2]:
        return text[0::2]
    return text


def _table_markdown(rows: list) -> str:
    """把表格单元格转为 Markdown 表格，空表返回空串。"""
    cleaned = []
    for row in rows:
        cells = [
            "" if cell is None else _dedupe_text(" ".join(str(cell).split()))
            for cell in row
        ]
        if any(cells):
            cleaned.append([cell.replace("|", "\\|") for cell in cells])
    if not cleaned:
        return ""
    width = max(len(row) for row in cleaned)
    padded = [row + [""] * (width - len(row)) for row in cleaned]
    lines = [
        "| " + " | ".join(padded[0]) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in padded[1:])
    return "\n".join(lines)


def _dedupe_chars(page):
    """过滤同一位置重复绘制的字符，返回过滤后的页面。"""
    seen = []

    def keep(obj):
        if obj.get("object_type") != "char":
            return True
        for char in seen:
            if (char["text"] == obj["text"]
                    and abs(char["x0"] - obj["x0"]) < 1.5
                    and abs(char["top"] - obj["top"]) < 1.5):
                return False
        seen.append(obj)
        return True

    return page.filter(keep)


def _page_blocks(page, include_tables: bool) -> tuple:
    """抽取一页的内容块，返回 Markdown 行列表、表格数与标题数。"""
    tables = page.find_tables() if include_tables else []
    table_items = []
    bboxes = []
    for table in tables:
        bboxes.append(table.bbox)
        markdown = _table_markdown(table.extract())
        if markdown:
            table_items.append((table.bbox[1], markdown))

    filtered = page.filter(lambda obj: not any(_center_inside(obj, bbox) for bbox in bboxes))
    filtered = _dedupe_chars(filtered)
    words = filtered.extract_words(extra_attrs=["size"])
    body_size = _body_size(words)

    items = []
    headings = 0
    for line in _group_lines(words):
        if not line["text"]:
            continue
        level = _heading_level(line["text"], line["size"], body_size)
        if level:
            headings += 1
            items.append((line["top"], "#" * level + " " + line["text"]))
        else:
            items.append((line["top"], line["text"]))
    items.extend(table_items)
    items.sort(key=lambda item: item[0])
    return [text for _, text in items], len(table_items), headings


def pdf_extract_markdown(args: dict) -> dict:
    """把 PDF 转成 Markdown 文件，返回页数、字符数、表格与警告。"""
    path = common.expand_path(common.require_str(args, "path"))
    output = common.expand_path(common.require_str(args, "output"))
    if not path.is_file():
        raise common.ToolError(f"文件不存在：{path}")
    include_tables = common.opt_bool(args, "include_tables", True)
    page_markers = common.opt_bool(args, "page_markers", True)
    password = common.opt_str(args, "password")
    backup = common.opt_bool(args, "backup", True)

    try:
        document = pdfplumber.open(path, password=password)
    except Exception as exc:
        raise common.ToolError(f"无法打开 PDF：{exc}") from None

    sections = []
    warnings = []
    characters = 0
    table_count = 0
    heading_count = 0
    try:
        for index, page in enumerate(document.pages, start=1):
            try:
                blocks, tables, headings = _page_blocks(page, include_tables)
            except Exception as exc:
                warnings.append(f"第 {index} 页解析失败：{exc}")
                blocks, tables, headings = [], 0, 0
            text = "\n\n".join(blocks)
            if not text.strip():
                warnings.append(f"第 {index} 页无文本层，可能为扫描件或空白页")
            characters += len(text.strip())
            table_count += tables
            heading_count += headings
            if page_markers:
                sections.append(f"<!-- page {index} -->\n\n{text}".rstrip())
            else:
                sections.append(text.rstrip())
    finally:
        document.close()

    if characters == 0 and table_count == 0:
        raise common.ToolError("PDF 未提取到文本或表格，可能是扫描件；需先 OCR 再转换")

    content = "\n\n".join(section for section in sections if section) + "\n"

    def writer(temp):
        with open(temp, "w", encoding="utf-8") as stream:
            stream.write(content)

    common.atomic_save(output, backup, writer)
    result = {
        "path": str(path),
        "output": str(output),
        "pages": len(sections),
        "characters": characters,
        "headings": heading_count,
        "tables": table_count,
    }
    if warnings:
        result["warnings"] = warnings
    return result
