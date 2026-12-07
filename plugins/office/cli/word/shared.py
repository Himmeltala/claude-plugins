# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\word\shared.py
# @Description: 文档打开、段落定位与公共校验辅助。

from __future__ import annotations
import re
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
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


def replace_spans(paragraph, matches, value_for_match, keep_breaks=False) -> int:
    runs = paragraph.runs
    if not runs:
        return 0

    texts = [run.text for run in runs]
    offsets = []
    position = 0
    for text in texts:
        offsets.append((position, position + len(text)))
        position += len(text)
    # 被替换区间跨 run 边界时，该边界处 run 文本开头的换行是渲染产物；
    # 替换后把它保留到新文本开头，避免占位符两端被合并成一行。
    protected = []
    if keep_breaks:
        for match in matches:
            for index, (left, right) in enumerate(offsets):
                if match.start() < left < match.end() and texts[index].startswith("\n"):
                    protected.append((match, left, index))

    protected = {(match, left) for match, left, _ in protected} if keep_breaks else set()
    new_texts = list(texts)
    replaced = 0
    for match in reversed(matches):
        value = value_for_match(match)
        if value is None:
            continue
        start, end = match.start(), match.end()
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
            if (match, left) in protected:
                new_texts[index] = "\n" + new_texts[index]
        replaced += 1

    for run, text in zip(runs, new_texts):
        if run.text != text:
            run.text = text
    return replaced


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
