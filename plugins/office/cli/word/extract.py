# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\cli\word\extract.py
# @Description: 按文档顺序抽取正文为 Markdown。

from __future__ import annotations
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
import common
from word.shared import _open, _unique_cells


def _iter_body_blocks(doc):
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


def _table_to_markdown(table) -> str:
    rows = []
    for row in table.rows:
        cells = []
        for cell in _unique_cells(row):
            text = cell.text.replace("\n", " ").replace("|", "\\|").strip()
            cells.append(text)
        rows.append(cells)
    if not rows:
        return ""
    width = len(rows[0])
    if not width:
        return ""
    lines = [
        "| " + " | ".join(rows[0]) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    for row in rows[1:]:
        padded = row + [""] * (width - len(row))
        lines.append("| " + " | ".join(padded[:width]) + " |")
    return "\n".join(lines)


def word_extract_markdown(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    output = common.expand_path(common.require_str(args, "output"))
    include_tables = common.opt_bool(args, "include_tables", True)
    backup = common.opt_bool(args, "backup", True)

    doc = _open(path)
    blocks = []
    paragraphs = 0
    headings = 0
    tables = 0
    ordered_count = 0
    for block in _iter_body_blocks(doc):
        if isinstance(block, Table):
            tables += 1
            if include_tables:
                blocks.append(_table_to_markdown(block))
            continue
        paragraphs += 1
        text = block.text.strip()
        style = block.style.name if block.style is not None else ""
        if style.startswith("Heading ") and style[8:].isdigit():
            ordered_count = 0
            level = int(style[8:])
            headings += 1
            blocks.append("#" * level + " " + text)
        elif style == "List Bullet":
            ordered_count = 0
            blocks.append("- " + text)
        elif style == "List Number":
            ordered_count += 1
            blocks.append(f"{ordered_count}. " + text)
        else:
            ordered_count = 0
            blocks.append(text)

    content = "\n\n".join(item for item in blocks if item != "") + "\n"

    def writer(temp):
        with open(temp, "w", encoding="utf-8") as stream:
            stream.write(content)

    common.atomic_save(output, backup, writer)
    return {
        "path": str(path),
        "output": str(output),
        "paragraphs": paragraphs,
        "headings": headings,
        "tables": tables,
    }
