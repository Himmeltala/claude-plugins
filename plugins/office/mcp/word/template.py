from __future__ import annotations
import copy
import re
import common
from word.constants import FILL_MODES
from word.shared import (
    _open, _find_table, _iter_all_paragraphs, _unique_cells,
)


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
    target = common.resolve_target(args)
    path, output, backup = target.path, target.output, target.backup
    selector = args.get("table")
    if selector is None:
        raise common.ToolError("缺少参数 table")
    rows = common.require_list(args, "rows")
    for values in rows:
        if not isinstance(values, list):
            raise common.ToolError("rows 的每个元素必须是数组")
    mode = common.opt_str(args, "mode") or "replace"
    if mode not in FILL_MODES:
        raise common.ToolError("mode 只能是 replace 或 append")
    header_rows = common.opt_int(args, "header_rows", 1)
    if header_rows < 1:
        raise common.ToolError("header_rows 必须大于 0")
    prototype_row = args.get("prototype_row")
    if prototype_row is not None and not isinstance(prototype_row, int):
        raise common.ToolError("prototype_row 必须是整数")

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
    target = common.resolve_target(args)
    path, output, backup = target.path, target.output, target.backup
    values = args.get("values")
    if not isinstance(values, dict):
        raise common.ToolError("values 必须是对象")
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
