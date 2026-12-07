# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\excel\create.py
# @Description: 新建工作簿：表头样式、列宽、冻结、筛选与合并。

from __future__ import annotations
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import column_index_from_string

import common
from excel.shared import CELL_BORDER


def _estimate_width(values) -> int:
    widest = 0
    for value in values:
        if value is None:
            continue
        for line in str(value).split("\n"):
            widest = max(widest, sum(2 if ord(ch) > 127 else 1 for ch in line))
    return max(8, min(60, widest + 2))


def _resolve_column(value, headers) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        if value < 1:
            raise common.ToolError("列号必须从 1 开始")
        return value
    if isinstance(value, str):
        if value in headers:
            return headers.index(value) + 1
        if re.fullmatch(r"[A-Za-z]{1,3}", value):
            return column_index_from_string(value.upper())
        raise common.ToolError(f"找不到列：{value}")
    raise common.ToolError("列必须是列号或表头名")


def _column_letter(value, headers) -> str:
    return get_column_letter(_resolve_column(value, headers))


def _write_sheet(worksheet, spec: dict, styles: dict) -> None:
    headers = spec.get("headers") or []
    rows = spec.get("rows") or []
    if not isinstance(headers, list) or not isinstance(rows, list):
        raise common.ToolError("sheet 的 headers 与 rows 必须是数组")

    columns = len(headers)
    if not columns:
        columns = max((len(row) for row in rows), default=0)
    if not columns:
        return

    for index, value in enumerate(headers, start=1):
        worksheet.cell(1, index, value)
    for row_index, row in enumerate(rows, start=2):
        for column in range(1, columns + 1):
            value = row[column - 1] if column - 1 < len(row) else None
            worksheet.cell(row_index, column, value)

    max_row = 1 + len(rows) if headers else len(rows)
    header_fill = styles.get("header_fill", "D9D9D9")
    data_alignment = Alignment(vertical="center", wrap_text=True)

    if headers:
        for column in range(1, columns + 1):
            cell = worksheet.cell(1, column)
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor=header_fill)
            cell.border = CELL_BORDER
            cell.alignment = Alignment(
                horizontal="center", vertical="center", wrap_text=True
            )
        data_start = 2
    else:
        data_start = 1

    for row_index in range(data_start, max_row + 1):
        for column in range(1, columns + 1):
            cell = worksheet.cell(row_index, column)
            cell.border = CELL_BORDER
            cell.alignment = data_alignment

    for item in spec.get("text_columns") or []:
        column = _resolve_column(item, headers)
        for row_index in range(1, max_row + 1):
            cell = worksheet.cell(row_index, column)
            if cell.value is not None and not isinstance(cell.value, str):
                cell.value = str(cell.value)
            cell.number_format = "@"

    for name, number_format in (spec.get("number_formats") or {}).items():
        column = _resolve_column(name, headers)
        for row_index in range(data_start, max_row + 1):
            worksheet.cell(row_index, column).number_format = str(number_format)

    widths = spec.get("widths")
    if isinstance(widths, (int, float)) and not isinstance(widths, bool):
        for column in range(1, columns + 1):
            worksheet.column_dimensions[get_column_letter(column)].width = widths
    elif isinstance(widths, dict):
        for key, width in widths.items():
            worksheet.column_dimensions[_column_letter(key, headers)].width = width
    else:
        for column in range(1, columns + 1):
            values = [
                worksheet.cell(row_index, column).value
                for row_index in range(1, max_row + 1)
            ]
            worksheet.column_dimensions[get_column_letter(column)].width = (
                _estimate_width(values)
            )

    if spec.get("freeze"):
        worksheet.freeze_panes = spec["freeze"]
    if spec.get("autofilter"):
        worksheet.auto_filter.ref = f"A1:{get_column_letter(columns)}{max_row}"
    for ref in spec.get("merges") or []:
        worksheet.merge_cells(ref)


def excel_create(args: dict) -> dict:
    output = common.expand_path(common.require_str(args, "output"))
    sheets = common.require_list(args, "sheets")
    backup = common.opt_bool(args, "backup", True)
    styles = args.get("styles") or {}

    workbook = Workbook()
    workbook.remove(workbook.active)
    names = []
    for index, spec in enumerate(sheets, start=1):
        if not isinstance(spec, dict):
            raise common.ToolError("sheets 的每个元素必须是对象")
        name = str(spec.get("name") or f"Sheet{index}")
        if name in workbook.sheetnames:
            raise common.ToolError(f"sheet 名称重复：{name}")
        worksheet = workbook.create_sheet(title=name)
        _write_sheet(worksheet, spec, styles)
        names.append(name)

    common.atomic_save(output, backup, lambda temp: workbook.save(str(temp)))
    return {"path": str(output), "sheets": names}
