# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\word\inspect.py
# @Description: 查看 docx 结构：样式、大纲、表格、节与属性。

from __future__ import annotations
import common
from word.shared import _open, _heading_level, _table_merged_cells


def word_inspect(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    include_text = common.opt_bool(args, "include_text", False)
    max_paragraphs = common.opt_int(args, "max_paragraphs", 20)
    max_table_rows = common.opt_int(args, "max_table_rows", 5)

    doc = _open(path)
    style_usage = {}
    outline = []
    for index, paragraph in enumerate(doc.paragraphs):
        name = paragraph.style.name if paragraph.style is not None else ""
        style_usage[name] = style_usage.get(name, 0) + 1
        level = _heading_level(name)
        if level and paragraph.text.strip():
            outline.append({"index": index, "level": level, "text": paragraph.text})

    tables = []
    for index, table in enumerate(doc.tables):
        sample_rows = []
        for row in table.rows[:max_table_rows]:
            sample_rows.append([cell.text for cell in row.cells])
        tables.append({
            "index": index,
            "rows": len(table.rows),
            "columns": len(table.columns),
            "merged_cells": _table_merged_cells(table),
            "sample_rows": sample_rows,
        })

    sections = []
    for section in doc.sections:
        margins = {
            "top": round(section.top_margin.cm, 2),
            "bottom": round(section.bottom_margin.cm, 2),
            "left": round(section.left_margin.cm, 2),
            "right": round(section.right_margin.cm, 2),
        }
        sections.append({
            "page_width_cm": round(section.page_width.cm, 2),
            "page_height_cm": round(section.page_height.cm, 2),
            "margins_cm": margins,
            "header_text": "\n".join(
                p.text for p in section.header.paragraphs if p.text.strip()
            ),
            "footer_text": "\n".join(
                p.text for p in section.footer.paragraphs if p.text.strip()
            ),
        })

    properties = doc.core_properties
    result = {
        "path": str(path),
        "paragraph_count": len(doc.paragraphs),
        "style_usage": style_usage,
        "outline": outline,
        "tables": tables,
        "sections": sections,
        "images": len(doc.inline_shapes),
        "properties": {
            "title": properties.title or "",
            "subject": properties.subject or "",
            "author": properties.author or "",
        },
    }
    if include_text:
        result["text"] = [
            p.text for p in doc.paragraphs if p.text.strip()
        ][:max_paragraphs]
    return result
