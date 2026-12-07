# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\word\markdown.py
# @Description: Markdown 转 docx。

from __future__ import annotations
import re
import common
from word.blocks import _build_document


INLINE_RE = re.compile(r"(\*\*[^*\n]+\*\*|`[^`\n]+`|\[[^\]\n]+\]\([^)\n]+\))")


def _parse_inline(text: str) -> list:
    runs = []
    for piece in INLINE_RE.split(text):
        if not piece:
            continue
        if piece.startswith("**") and piece.endswith("**") and len(piece) > 4:
            runs.append({"text": piece[2:-2], "bold": True})
        elif piece.startswith("`") and piece.endswith("`") and len(piece) > 2:
            runs.append({"text": piece[1:-1], "code": True})
        elif piece.startswith("[") and "](" in piece and piece.endswith(")"):
            runs.append({"text": piece[1:piece.index("]")], "link": True})
        else:
            runs.append({"text": piece})
    return runs


def _split_table_row(line: str) -> list:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [cell.strip() for cell in text.split("|")]


def _is_table_separator(line: str) -> bool:
    if "|" not in line:
        return False
    cells = _split_table_row(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def parse_markdown(markdown: str) -> list:
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    buffer = []

    def flush():
        if buffer:
            blocks.append({
                "type": "paragraph",
                "runs": _parse_inline("\n".join(buffer)),
            })
            buffer.clear()

    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped:
            flush()
            index += 1
            continue

        if stripped.startswith("```"):
            flush()
            language = stripped[3:].strip()
            index += 1
            code_lines = []
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            blocks.append({
                "type": "code",
                "text": "\n".join(code_lines),
                "lang": language,
            })
            continue

        match = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if match:
            flush()
            blocks.append({
                "type": "heading",
                "level": len(match.group(1)),
                "text": match.group(2).strip(),
            })
            index += 1
            continue

        if "|" in stripped and index + 1 < len(lines) and _is_table_separator(lines[index + 1]):
            flush()
            headers = _split_table_row(stripped)
            index += 2
            rows = []
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                rows.append(_split_table_row(lines[index]))
                index += 1
            blocks.append({"type": "table", "headers": headers, "rows": rows})
            continue

        if re.match(r"^[-*]\s+", stripped):
            flush()
            items = []
            while index < len(lines) and re.match(r"^[-*]\s+", lines[index].strip()):
                items.append(re.sub(r"^[-*]\s+", "", lines[index].strip()))
                index += 1
            blocks.append({"type": "list", "items": items, "ordered": False})
            continue

        if re.match(r"^\d+\.\s+", stripped):
            flush()
            items = []
            while index < len(lines) and re.match(r"^\d+\.\s+", lines[index].strip()):
                items.append(re.sub(r"^\d+\.\s+", "", lines[index].strip()))
                index += 1
            blocks.append({"type": "list", "items": items, "ordered": True})
            continue

        if stripped.startswith(">"):
            flush()
            quote_lines = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote_lines.append(lines[index].strip()[1:].strip())
                index += 1
            blocks.append({
                "type": "paragraph",
                "quote": True,
                "runs": _parse_inline("\n".join(quote_lines)),
            })
            continue

        match = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if match:
            flush()
            blocks.append({
                "type": "image",
                "path": match.group(2),
                "caption": match.group(1),
            })
            index += 1
            continue

        buffer.append(stripped)
        index += 1
    flush()
    return blocks


def word_markdown(args: dict) -> dict:
    markdown = common.require_str(args, "markdown")
    blocks = parse_markdown(markdown)
    return _build_document(args, blocks)
