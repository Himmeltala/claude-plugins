# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-09 23:47:49
# @FilePath: \plugins\office\cli\word\blocks.py
# @Description: 文档内容块渲染：封面、标题、段落、列表、表格、代码与目录。

from __future__ import annotations
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
import common
from word.shared import ALIGNMENTS, HEADING_SIZES, PAGE_SIZES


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


def word_create(args: dict) -> dict:
    blocks = common.require_list(args, "blocks")
    return _build_document(args, blocks)
