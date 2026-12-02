from __future__ import annotations

import copy
import re

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph

import common

ALIGNMENTS = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}
HEADING_SIZES = {1: 22, 2: 16, 3: 14, 4: 12, 5: 10.5, 6: 10.5}
PAGE_SIZES = {"A4": (21.0, 29.7), "A3": (29.7, 42.0), "LETTER": (21.59, 27.94)}


def _open(path):
    if not path.is_file():
        raise common.ToolError(f"文件不存在：{path}")
    try:
        return Document(str(path))
    except Exception as exc:
        raise common.ToolError(f"无法读取 docx：{exc}") from exc


def _heading_level(style_name):
    if style_name and style_name.startswith("Heading "):
        suffix = style_name.split(" ", 1)[1]
        if suffix.isdigit():
            return int(suffix)
    return None


def _table_merged_cells(table) -> int:
    count = 0
    for cell in table._tbl.iter(qn("w:tc")):
        properties = cell.find(qn("w:tcPr"))
        if properties is None:
            continue
        span = properties.find(qn("w:gridSpan"))
        if span is not None and int(span.get(qn("w:val"), "1")) > 1:
            count += 1
            continue
        if properties.find(qn("w:vMerge")) is not None:
            count += 1
    return count


def word_inspect(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    include_text = common.opt_bool(args, "include_text", False)
    max_paragraphs = common.opt_int(args, "max_paragraphs", 20)
    max_table_rows = common.opt_int(args, "max_table_rows", 5)

    doc = _open(path)
    style_usage = {}
    outline = []
    for paragraph in doc.paragraphs:
        name = paragraph.style.name if paragraph.style is not None else ""
        style_usage[name] = style_usage.get(name, 0) + 1
        level = _heading_level(name)
        if level and paragraph.text.strip():
            outline.append({"level": level, "text": paragraph.text})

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


def _set_style_font(style, name: str, size_pt=None, bold=False) -> None:
    style.font.name = name
    if size_pt is not None:
        style.font.size = Pt(size_pt)
    style.font.bold = bold
    style.font.color.rgb = RGBColor(0, 0, 0)
    properties = style.element.get_or_add_rPr()
    properties.rFonts.set(qn("w:eastAsia"), name)


def _set_run_font(run, name: str, size_pt=None, bold=None, east_asia=None) -> None:
    run.font.name = name
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    if bold is not None:
        run.font.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)
    properties = run._r.get_or_add_rPr()
    properties.rFonts.set(qn("w:eastAsia"), east_asia or name)


def _setup_styles(doc, overrides: dict) -> None:
    overrides = overrides or {}
    body = overrides.get("body") or {}
    heading = overrides.get("heading") or {}

    normal = doc.styles["Normal"]
    _set_style_font(
        normal,
        body.get("font", "宋体"),
        body.get("size_pt", 10.5),
    )
    normal.paragraph_format.line_spacing = body.get("line_spacing", 1.5)
    normal.paragraph_format.space_after = Pt(0)

    sizes = dict(HEADING_SIZES)
    for key, value in (heading.get("sizes_pt") or {}).items():
        sizes[int(key)] = value
    for level in range(1, 7):
        _set_style_font(
            doc.styles[f"Heading {level}"],
            heading.get("font", "黑体"),
            sizes[level],
            bold=True,
        )


def _setup_page(section, page: dict) -> None:
    page = page or {}
    name = str(page.get("size", "A4")).upper()
    width, height = PAGE_SIZES.get(name, PAGE_SIZES["A4"])
    if page.get("width_cm") is not None:
        width = float(page["width_cm"])
    if page.get("height_cm") is not None:
        height = float(page["height_cm"])
    if page.get("orientation") == "landscape" and width < height:
        width, height = height, width
        section.orientation = WD_ORIENT.LANDSCAPE

    section.page_width = Cm(width)
    section.page_height = Cm(height)
    margins = page.get("margins_cm") or {}
    section.top_margin = Cm(float(margins.get("top", 2.54)))
    section.bottom_margin = Cm(float(margins.get("bottom", 2.54)))
    section.left_margin = Cm(float(margins.get("left", 3.17)))
    section.right_margin = Cm(float(margins.get("right", 3.17)))


def _add_field(paragraph, instruction: str) -> None:
    begin_run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    begin.set(qn("w:dirty"), "true")
    begin_run._r.append(begin)

    instruction_run = paragraph.add_run()
    node = OxmlElement("w:instrText")
    node.set(qn("xml:space"), "preserve")
    node.text = instruction
    instruction_run._r.append(node)

    separate_run = paragraph.add_run()
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    separate_run._r.append(separate)

    end_run = paragraph.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    end_run._r.append(end)


def _add_page_number(section) -> None:
    footer = section.footer
    paragraph = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_field(paragraph, " PAGE ")


def _add_toc(doc, depth: int) -> None:
    paragraph = doc.add_paragraph()
    _add_field(paragraph, f' TOC \\o "1-{depth}" \\h \\u ')
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is None:
        update = OxmlElement("w:updateFields")
        update.set(qn("w:val"), "true")
        settings.append(update)


def _shade_paragraph(paragraph, fill: str = "F2F2F2") -> None:
    properties = paragraph._p.get_or_add_pPr()
    shade = OxmlElement("w:shd")
    shade.set(qn("w:val"), "clear")
    shade.set(qn("w:color"), "auto")
    shade.set(qn("w:fill"), fill)
    properties.append(shade)


def _border_paragraph(paragraph) -> None:
    properties = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    for side in ("top", "left", "bottom", "right"):
        border = OxmlElement(f"w:{side}")
        border.set(qn("w:val"), "single")
        border.set(qn("w:sz"), "4")
        border.set(qn("w:space"), "4")
        border.set(qn("w:color"), "BFBFBF")
        borders.append(border)
    properties.append(borders)


def _shade_cell(cell, fill: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shade = OxmlElement("w:shd")
    shade.set(qn("w:val"), "clear")
    shade.set(qn("w:color"), "auto")
    shade.set(qn("w:fill"), fill)
    properties.append(shade)


def _add_cover(doc, block: dict) -> None:
    for _ in range(6):
        doc.add_paragraph()
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(block.get("title", ""))
    _set_run_font(run, "黑体", 26, bold=True)

    if block.get("subtitle"):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(block["subtitle"])
        _set_run_font(run, "黑体", 16)

    for _ in range(6):
        doc.add_paragraph()
    details = [block.get("author"), block.get("date")]
    for detail in details:
        if not detail:
            continue
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(detail)
        _set_run_font(run, "宋体", 12)
    doc.add_page_break()


def _add_paragraph(doc, block: dict) -> None:
    paragraph = doc.add_paragraph()
    alignment = block.get("align")
    if alignment in ALIGNMENTS:
        paragraph.alignment = ALIGNMENTS[alignment]
    if block.get("first_line_indent"):
        paragraph.paragraph_format.first_line_indent = Pt(21)
    if block.get("quote"):
        paragraph.paragraph_format.left_indent = Cm(0.74)
        paragraph.paragraph_format.right_indent = Cm(0.74)

    runs = block.get("runs")
    if runs:
        for item in runs:
            run = paragraph.add_run(str(item.get("text", "")))
            if item.get("bold"):
                run.font.bold = True
            if item.get("italic"):
                run.font.italic = True
            if item.get("code"):
                _set_run_font(run, "Consolas", 9.5, east_asia="宋体")
        return

    run = paragraph.add_run(block.get("text", ""))
    if block.get("bold"):
        run.font.bold = True
    if block.get("italic"):
        run.font.italic = True


def _add_list(doc, block: dict) -> None:
    style = "List Number" if block.get("ordered") else "List Bullet"
    for item in block.get("items") or []:
        doc.add_paragraph(str(item), style=style)


def _add_table(doc, block: dict) -> None:
    headers = block.get("headers") or []
    rows = block.get("rows") or []
    if not isinstance(headers, list) or not headers:
        raise common.ToolError("表格缺少 headers")
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    for column, text in enumerate(headers):
        cell = table.rows[0].cells[column]
        cell.text = str(text)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        for paragraph in cell.paragraphs:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in paragraph.runs:
                run.font.bold = True
        if block.get("header_fill"):
            _shade_cell(cell, block["header_fill"])

    for index, row in enumerate(rows, start=1):
        for column in range(len(headers)):
            value = row[column] if column < len(row) else ""
            cell = table.rows[index].cells[column]
            cell.text = "" if value is None else str(value)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER

    widths = block.get("widths_cm")
    if widths:
        for row in table.rows:
            for column, width in enumerate(widths[:len(headers)]):
                row.cells[column].width = Cm(float(width))

    header_properties = table.rows[0]._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    header_properties.append(repeat)


def _add_code(doc, block: dict) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(4)
    _border_paragraph(paragraph)
    _shade_paragraph(paragraph)
    run = paragraph.add_run()
    _set_run_font(run, "Consolas", 9, east_asia="宋体")
    lines = str(block.get("text", "")).split("\n")
    for index, line in enumerate(lines):
        if index:
            run.add_break()
        run.add_text(line)


def _add_image(doc, block: dict) -> None:
    image_path = common.expand_path(str(block.get("path", "")))
    if not image_path.is_file():
        raise common.ToolError(f"图片不存在：{image_path}")
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    width = float(block.get("width_cm", 14.5))
    paragraph.add_run().add_picture(str(image_path), width=Cm(width))
    if block.get("caption"):
        caption = doc.add_paragraph()
        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = caption.add_run(block["caption"])
        _set_run_font(run, "宋体", 9)


def _add_blocks(doc, blocks: list) -> None:
    for block in blocks:
        if not isinstance(block, dict):
            raise common.ToolError("内容块必须是对象")
        kind = block.get("type")
        if kind == "cover":
            _add_cover(doc, block)
        elif kind == "heading":
            level = int(block.get("level", 1))
            if not 1 <= level <= 6:
                raise common.ToolError("heading 的 level 必须在 1 到 6 之间")
            doc.add_heading(str(block.get("text", "")), level=level)
        elif kind == "paragraph":
            _add_paragraph(doc, block)
        elif kind == "list":
            _add_list(doc, block)
        elif kind == "table":
            _add_table(doc, block)
        elif kind == "code":
            _add_code(doc, block)
        elif kind == "image":
            _add_image(doc, block)
        elif kind == "page_break":
            doc.add_page_break()
        elif kind == "toc":
            _add_toc(doc, int(block.get("depth", 3)))
        else:
            raise common.ToolError(f"未知内容块类型：{kind}")


def _build_document(args: dict, blocks: list) -> dict:
    output = common.expand_path(common.require_str(args, "output"))
    backup = common.opt_bool(args, "backup", True)

    doc = Document()
    _setup_styles(doc, args.get("styles") or {})
    _setup_page(doc.sections[0], args.get("page") or {})

    header = common.opt_str(args, "header")
    footer = common.opt_str(args, "footer")
    if header:
        doc.sections[0].header.paragraphs[0].text = header
    if footer:
        doc.sections[0].footer.paragraphs[0].text = footer
    if common.opt_bool(args, "page_number", False):
        _add_page_number(doc.sections[0])

    properties = args.get("properties") or {}
    if properties.get("title"):
        doc.core_properties.title = str(properties["title"])
    if properties.get("subject"):
        doc.core_properties.subject = str(properties["subject"])
    if properties.get("author"):
        doc.core_properties.author = str(properties["author"])

    _add_blocks(doc, blocks)
    common.atomic_save(output, backup, lambda temp: doc.save(str(temp)))
    return {
        "path": str(output),
        "blocks": len(blocks),
        "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables),
        "images": len(doc.inline_shapes),
    }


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


def word_create(args: dict) -> dict:
    blocks = common.require_list(args, "blocks")
    return _build_document(args, blocks)


def word_markdown(args: dict) -> dict:
    markdown = common.require_str(args, "markdown")
    blocks = parse_markdown(markdown)
    return _build_document(args, blocks)


def _iter_table_paragraphs(table):
    for row in table.rows:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                yield paragraph
            for nested in cell.tables:
                yield from _iter_table_paragraphs(nested)


def _iter_all_paragraphs(doc):
    for paragraph in doc.paragraphs:
        yield paragraph
    for table in doc.tables:
        yield from _iter_table_paragraphs(table)
    for section in doc.sections:
        for container in (section.header, section.footer):
            for paragraph in container.paragraphs:
                yield paragraph
            for table in container.tables:
                yield from _iter_table_paragraphs(table)


def _build_placeholder_pattern(pattern: str):
    if "key" not in pattern:
        raise common.ToolError("pattern 必须包含 key 作为占位符名")
    prefix, suffix = pattern.split("key", 1)
    return re.compile(re.escape(prefix) + r"([^{}]+)" + re.escape(suffix))


def _replace_in_paragraph(paragraph, regex, values: dict, stats: dict) -> None:
    runs = paragraph.runs
    if not runs:
        return
    texts = [run.text for run in runs]
    full = "".join(texts)
    matches = list(regex.finditer(full))
    if not matches:
        return

    new_texts = list(texts)
    for match in reversed(matches):
        key = match.group(1)
        if key not in values:
            stats["unmatched"].add(key)
            continue
        value = "" if values[key] is None else str(values[key])
        start, end = match.start(), match.end()

        offsets = []
        position = 0
        for text in texts:
            offsets.append((position, position + len(text)))
            position += len(text)
        first = next(i for i, (_, right) in enumerate(offsets) if right > start)

        for index, (left, right) in enumerate(offsets):
            if right <= start or left >= end:
                continue
            local_start = max(start, left) - left
            local_end = min(end, right) - left
            if index == first:
                new_texts[index] = (
                    new_texts[index][:local_start] + value + new_texts[index][local_end:]
                )
            else:
                new_texts[index] = new_texts[index][:local_start] + new_texts[index][local_end:]
        stats["replaced"] += 1

    for run, text in zip(runs, new_texts):
        if run.text != text:
            run.text = text


def _remaining_placeholders(doc, regex) -> list:
    remaining = set()
    for paragraph in _iter_all_paragraphs(doc):
        text = "".join(run.text for run in paragraph.runs)
        for match in regex.finditer(text):
            remaining.add(match.group(1))
    return sorted(remaining)


def _find_table(doc, selector):
    if isinstance(selector, int) and not isinstance(selector, bool):
        if selector < 0 or selector >= len(doc.tables):
            raise common.ToolError(
                f"表格序号超出范围：{selector}，共 {len(doc.tables)} 个表格"
            )
        return selector, doc.tables[selector]

    if (isinstance(selector, list) and selector
            and all(isinstance(item, str) for item in selector)):
        for index, table in enumerate(doc.tables):
            for row in table.rows[:30]:
                texts = [cell.text.strip() for cell in row.cells]
                if all(any(text == name for text in texts) for name in selector):
                    return index, table
        raise common.ToolError(
            "找不到同时包含这些表头的表格行：" + "、".join(selector)
        )

    raise common.ToolError("table 必须是表格序号或表头文字数组")


def _unique_cells(row) -> list:
    seen = set()
    cells = []
    for cell in row.cells:
        if cell._tc in seen:
            continue
        seen.add(cell._tc)
        cells.append(cell)
    return cells


def _set_cell_text(cell, text) -> None:
    paragraphs = cell.paragraphs
    paragraph = paragraphs[0]
    for extra in paragraphs[1:]:
        extra._p.getparent().remove(extra._p)
    runs = paragraph.runs
    value = "" if text is None else str(text)
    if runs:
        for extra in runs[1:]:
            extra._r.getparent().remove(extra._r)
        runs[0].text = value
    else:
        paragraph.add_run(value)


def _pick_prototype_row(table, header_rows: int, prototype_row):
    rows = table.rows
    if prototype_row is not None:
        index = int(prototype_row)
        if index < 0 or index >= len(rows):
            raise common.ToolError(f"prototype_row 超出范围：{index}")
        return rows[index]

    data_rows = list(rows[header_rows:])
    for row in reversed(data_rows):
        if any(cell.text.strip() for cell in row.cells):
            return row
    if data_rows:
        return data_rows[0]
    return rows[min(header_rows, len(rows)) - 1]


def _fill_row(row, values: list, warnings: list) -> None:
    cells = _unique_cells(row)
    for index, cell in enumerate(cells):
        value = values[index] if index < len(values) else ""
        _set_cell_text(cell, value)
    if len(values) > len(cells):
        warnings.append(
            f"数据列数 {len(values)} 超过表格列数 {len(cells)}，多余值已忽略"
        )


def word_fill_table(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    selector = args.get("table")
    if selector is None:
        raise common.ToolError("缺少参数 table")
    rows = common.require_list(args, "rows")
    for values in rows:
        if not isinstance(values, list):
            raise common.ToolError("rows 的每个元素必须是数组")
    output_value = common.opt_str(args, "output")
    output = common.expand_path(output_value) if output_value else path
    mode = common.opt_str(args, "mode") or "replace"
    if mode not in ("replace", "append"):
        raise common.ToolError("mode 只能是 replace 或 append")
    header_rows = common.opt_int(args, "header_rows", 1)
    if header_rows < 1:
        raise common.ToolError("header_rows 必须大于 0")
    prototype_row = args.get("prototype_row")
    if prototype_row is not None and not isinstance(prototype_row, int):
        raise common.ToolError("prototype_row 必须是整数")
    backup = common.opt_bool(args, "backup", True)

    doc = _open(path)
    table_index, table = _find_table(doc, selector)
    prototype = _pick_prototype_row(table, header_rows, prototype_row)
    prototype_xml = copy.deepcopy(prototype._tr)
    warnings = []

    if mode == "replace":
        for row in list(table.rows[header_rows:]):
            table._tbl.remove(row._tr)

    for values in rows:
        table._tbl.append(copy.deepcopy(prototype_xml))
        _fill_row(table.rows[-1], values, warnings)

    common.atomic_save(output, backup, lambda temp: doc.save(str(temp)))
    return {
        "path": str(path),
        "output": str(output),
        "table_index": table_index,
        "rows_written": len(rows),
        "warnings": warnings,
    }


def word_fill_placeholders(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    values = args.get("values")
    if not isinstance(values, dict):
        raise common.ToolError("values 必须是对象")
    output_value = common.opt_str(args, "output")
    output = common.expand_path(output_value) if output_value else path
    backup = common.opt_bool(args, "backup", True)
    pattern = common.opt_str(args, "pattern") or "{{key}}"
    strict = common.opt_bool(args, "strict", False)

    regex = _build_placeholder_pattern(pattern)
    doc = _open(path)
    stats = {"replaced": 0, "unmatched": set()}
    for paragraph in _iter_all_paragraphs(doc):
        _replace_in_paragraph(paragraph, regex, values, stats)
    if strict and stats["unmatched"]:
        raise common.ToolError(
            "以下占位符没有对应值：" + "、".join(sorted(stats["unmatched"]))
        )

    remaining = _remaining_placeholders(doc, regex)
    common.atomic_save(output, backup, lambda temp: doc.save(str(temp)))
    return {
        "path": str(path),
        "output": str(output),
        "replaced": stats["replaced"],
        "unmatched_keys": sorted(stats["unmatched"]),
        "remaining_placeholders": remaining,
    }


_EDIT_OPERATIONS = {"replace", "insert_paragraph", "delete_paragraph", "delete_table"}
_EDIT_SCOPES = {"all", "body", "tables", "headers_footers"}


def _scope_paragraphs(doc, scope: str):
    if scope == "body":
        return list(doc.paragraphs)
    if scope == "tables":
        result = []
        for table in doc.tables:
            result.extend(_iter_table_paragraphs(table))
        return result
    if scope == "headers_footers":
        result = []
        for section in doc.sections:
            for container in (section.header, section.footer):
                result.extend(container.paragraphs)
                for table in container.tables:
                    result.extend(_iter_table_paragraphs(table))
        return result
    if scope == "all":
        return list(_iter_all_paragraphs(doc))
    raise common.ToolError("scope 只能是 all、body、tables 或 headers_footers")


def _replace_paragraph_text(paragraph, regex, replacement: str) -> int:
    runs = paragraph.runs
    if not runs:
        return 0
    texts = [run.text for run in runs]
    full = "".join(texts)
    matches = list(regex.finditer(full))
    if not matches:
        return 0
    if any(match.start() == match.end() for match in matches):
        raise common.ToolError("find 不能匹配空字符串，请改写正则")

    new_texts = list(texts)
    offsets = []
    position = 0
    for text in texts:
        offsets.append((position, position + len(text)))
        position += len(text)

    for match in reversed(matches):
        start, end = match.start(), match.end()
        first = next(i for i, (_, right) in enumerate(offsets) if right > start)
        for index, (left, right) in enumerate(offsets):
            if right <= start or left >= end:
                continue
            local_start = max(start, left) - left
            local_end = min(end, right) - left
            if index == first:
                new_texts[index] = (
                    new_texts[index][:local_start]
                    + replacement
                    + new_texts[index][local_end:]
                )
            else:
                new_texts[index] = new_texts[index][:local_start] + new_texts[index][local_end:]

    for run, text in zip(runs, new_texts):
        if run.text != text:
            run.text = text
    return len(matches)


def _find_body_paragraph(doc, selector):
    paragraphs = doc.paragraphs
    if isinstance(selector, int) and not isinstance(selector, bool):
        if selector < 0 or selector >= len(paragraphs):
            raise common.ToolError(
                f"段落序号超出范围：{selector}，共 {len(paragraphs)} 段"
            )
        return paragraphs[selector]
    if isinstance(selector, str):
        for paragraph in paragraphs:
            if paragraph.text == selector:
                return paragraph
        raise common.ToolError(f"找不到文本完全匹配的段落：{selector}")
    raise common.ToolError("selector 必须是段落序号或完整文本")


def word_edit(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    operation = common.require_str(args, "operation")
    if operation not in _EDIT_OPERATIONS:
        raise common.ToolError("不支持的 operation：" + operation)
    backup = common.opt_bool(args, "backup", True)
    output_value = common.opt_str(args, "output")
    output = common.expand_path(output_value) if output_value else path

    doc = _open(path)
    try:
        if operation == "replace":
            find = common.require_str(args, "find")
            replacement = args.get("replace")
            if not isinstance(replacement, str):
                raise common.ToolError("参数 replace 必须是字符串")
            use_regex = common.opt_bool(args, "regex", False)
            case_sensitive = common.opt_bool(args, "case_sensitive", True)
            scope = common.opt_str(args, "scope", "all")
            if scope not in _EDIT_SCOPES:
                raise common.ToolError("scope 只能是 all、body、tables 或 headers_footers")
            flags = 0 if case_sensitive else re.IGNORECASE
            try:
                regex = re.compile(find if use_regex else re.escape(find), flags)
            except re.error as exc:
                raise common.ToolError(f"正则表达式不正确：{exc}") from exc
            changed = 0
            for paragraph in _scope_paragraphs(doc, scope):
                changed += _replace_paragraph_text(paragraph, regex, replacement)
        elif operation == "insert_paragraph":
            selector = args.get("selector")
            text = common.require_str(args, "text")
            position = common.opt_str(args, "position", "after")
            if position not in ("before", "after"):
                raise common.ToolError("position 只能是 before 或 after")
            style = common.opt_str(args, "style")
            if style is not None and style not in [item.name for item in doc.styles]:
                raise common.ToolError(f"样式不存在：{style}")
            target = _find_body_paragraph(doc, selector)
            created = target.insert_paragraph_before(text, style=style)
            if position == "after":
                target._p.addnext(created._p)
            changed = 1
        elif operation == "delete_paragraph":
            target = _find_body_paragraph(doc, args.get("selector"))
            parent = target._p.getparent()
            parent.remove(target._p)
            changed = 1
        else:
            _, table = _find_table(doc, args.get("table"))
            parent = table._tbl.getparent()
            parent.remove(table._tbl)
            changed = 1

        common.atomic_save(output, backup, lambda temp: doc.save(str(temp)))
        return {
            "path": str(path),
            "output": str(output),
            "operation": operation,
            "changed": changed,
            "warnings": [],
        }
    finally:
        doc = None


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
            level = int(style[8:])
            headings += 1
            blocks.append("#" * level + " " + text)
        elif style == "List Bullet":
            blocks.append("- " + text)
        elif style == "List Number":
            blocks.append("1. " + text)
        else:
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


TOOLS = {
    "word_inspect": {
        "schema": {
            "name": "word_inspect",
            "description": "查看 docx 结构：样式、标题大纲、表格、节、页眉页脚与文档属性；默认不返回正文。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "docx 路径"},
                    "include_text": {
                        "type": "boolean",
                        "default": False,
                        "description": "是否附带段落文本",
                    },
                    "max_paragraphs": {
                        "type": "integer",
                        "default": 20,
                        "description": "附带文本时的段落上限",
                    },
                    "max_table_rows": {
                        "type": "integer",
                        "default": 5,
                        "description": "每张表返回的样例行数",
                    },
                },
                "required": ["path"],
            },
        },
        "handler": word_inspect,
    },
    "word_create": {
        "schema": {
            "name": "word_create",
            "description": "新建 docx：封面、标题、段落、列表、表格、代码、图片、分页与目录。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "output": {"type": "string", "description": "输出路径"},
                    "blocks": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "内容块数组",
                    },
                    "page": {"type": "object", "description": "纸张与页边距覆盖"},
                    "styles": {"type": "object", "description": "字体字号覆盖"},
                    "header": {"type": "string"},
                    "footer": {"type": "string"},
                    "page_number": {"type": "boolean", "default": False},
                    "properties": {"type": "object"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["output", "blocks"],
            },
        },
        "handler": word_create,
    },
    "word_markdown": {
        "schema": {
            "name": "word_markdown",
            "description": "把 Markdown 转成 docx，支持标题、段落、列表、表格、代码块、图片与引用。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "output": {"type": "string", "description": "输出路径"},
                    "markdown": {"type": "string", "description": "Markdown 文本"},
                    "page": {"type": "object"},
                    "styles": {"type": "object"},
                    "header": {"type": "string"},
                    "footer": {"type": "string"},
                    "page_number": {"type": "boolean", "default": False},
                    "properties": {"type": "object"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["output", "markdown"],
            },
        },
        "handler": word_markdown,
    },
    "word_fill_placeholders": {
        "schema": {
            "name": "word_fill_placeholders",
            "description": "替换 docx 正文、表格、页眉页脚中的占位符，默认形态 {{key}}。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "模板路径"},
                    "values": {"type": "object", "description": "键值对"},
                    "output": {"type": "string"},
                    "pattern": {"type": "string", "default": "{{key}}"},
                    "strict": {"type": "boolean", "default": False},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "values"],
            },
        },
        "handler": word_fill_placeholders,
    },
    "word_fill_table": {
        "schema": {
            "name": "word_fill_table",
            "description": "按序号或表头定位 docx 表格，替换或追加数据行，保留原型行样式与行高。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "模板路径"},
                    "table": {
                        "oneOf": [
                            {"type": "integer"},
                            {"type": "array", "items": {"type": "string"}},
                        ],
                        "description": "表格序号或表头文字数组",
                    },
                    "rows": {
                        "type": "array",
                        "items": {"type": "array"},
                        "description": "二维数组",
                    },
                    "output": {"type": "string"},
                    "mode": {
                        "type": "string",
                        "enum": ["replace", "append"],
                        "default": "replace",
                    },
                    "header_rows": {"type": "integer", "default": 1},
                    "prototype_row": {"type": "integer"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "table", "rows"],
            },
        },
        "handler": word_fill_table,
    },
    "word_edit": {
        "schema": {
            "name": "word_edit",
            "description": "编辑已有 docx：替换正文或表格文字、按序号或文本插入删除段落、删除整张表格。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "operation": {
                        "type": "string",
                        "enum": [
                            "replace", "insert_paragraph",
                            "delete_paragraph", "delete_table",
                        ],
                    },
                    "find": {"type": "string", "description": "replace 要查找的文本"},
                    "replace": {"type": "string", "description": "replace 的替换文本，按字面写入"},
                    "regex": {"type": "boolean", "default": False},
                    "case_sensitive": {"type": "boolean", "default": True},
                    "scope": {
                        "type": "string",
                        "enum": ["all", "body", "tables", "headers_footers"],
                        "default": "all",
                    },
                    "selector": {
                        "oneOf": [{"type": "integer"}, {"type": "string"}],
                        "description": "正文段落序号（从 0 开始）或完整文本",
                    },
                    "position": {
                        "type": "string",
                        "enum": ["before", "after"],
                        "default": "after",
                    },
                    "text": {"type": "string"},
                    "style": {"type": "string"},
                    "table": {
                        "oneOf": [
                            {"type": "integer"},
                            {"type": "array", "items": {"type": "string"}},
                        ],
                        "description": "表格序号或表头文字数组",
                    },
                    "output": {"type": "string"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "operation"],
            },
        },
        "handler": word_edit,
    },
    "word_extract_markdown": {
        "schema": {
            "name": "word_extract_markdown",
            "description": "把 docx 正文按文档顺序抽取为 Markdown 文件：标题、段落、列表与表格。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "output": {"type": "string", "description": "Markdown 输出路径"},
                    "include_tables": {"type": "boolean", "default": True},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "output"],
            },
        },
        "handler": word_extract_markdown,
    },
}
