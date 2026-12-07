# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\excel\inspect.py
# @Description: 查看工作簿结构，读取区域数据并统计概况。

from __future__ import annotations
from datetime import date, datetime, time

from openpyxl.utils import get_column_letter

import common
from excel.shared import (
    _open, _cell_value, _resolve_sheet, _parse_range, _ensure_xlsx, header_names,
)

STYLE_SAMPLE_LIMIT = 3


def _describe_style(cell) -> dict:
    style = {"number_format": cell.number_format}
    font = cell.font
    if font is not None and (font.bold or font.italic):
        marked = []
        if font.bold:
            marked.append("bold")
        if font.italic:
            marked.append("italic")
        style["font"] = "+".join(marked)
    fill = cell.fill
    if fill is not None and fill.patternType == "solid":
        color = getattr(fill.fgColor, "rgb", None)
        if color and color not in ("00000000", "FFFFFFFF"):
            style["fill"] = str(color)
    border = cell.border
    if border is not None and any(
        getattr(side, "style", None)
        for side in (border.left, border.right, border.top, border.bottom)
    ):
        style["border"] = "有"
    alignment = cell.alignment
    if alignment is not None:
        marked = []
        if alignment.horizontal:
            marked.append(str(alignment.horizontal))
        if alignment.wrap_text:
            marked.append("wrap")
        if marked:
            style["align"] = "+".join(marked)
    return {key: value for key, value in style.items() if value is not None}


def excel_inspect(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    selector = args.get("sheet")
    sample_rows = common.opt_int(args, "sample_rows", 5)
    if sample_rows < 0:
        raise common.ToolError("sample_rows 不能为负数")

    workbook = _open(path)
    try:
        sheets = []
        for worksheet in workbook.worksheets:
            merged = [str(item) for item in worksheet.merged_cells.ranges][:30]
            sheets.append({
                "name": worksheet.title,
                "max_row": worksheet.max_row,
                "max_column": worksheet.max_column,
                "dimensions": worksheet.dimensions,
                "merged": merged,
                "images": len(getattr(worksheet, "_images", [])),
                "state": worksheet.sheet_state,
            })

        target = _resolve_sheet(workbook, selector)
        max_column = min(target.max_column, 50)
        samples = []
        for values in target.iter_rows(
            min_row=1,
            max_row=min(target.max_row, sample_rows),
            min_col=1,
            max_col=max_column,
            values_only=True,
        ):
            row = [_cell_value(value) for value in values]
            while row and row[-1] is None:
                row.pop()
            samples.append(row)

        widths = {}
        for letter, dimension in target.column_dimensions.items():
            if dimension.width is not None:
                widths[letter] = round(float(dimension.width), 2)

        style_rows = []
        for row_index, row in enumerate(target.iter_rows(
            min_row=1, max_row=min(target.max_row, STYLE_SAMPLE_LIMIT),
            min_col=1, max_col=max_column,
        ), start=1):
            style_rows.append([_describe_style(cell) for cell in row])

        sheet = {
            "name": target.title,
            "sample_rows": samples,
            "sample_row_styles": style_rows,
            "column_widths": widths,
            "freeze_panes": target.freeze_panes,
            "truncated_columns": target.max_column > 50,
        }
        result = {"path": str(path), "sheets": sheets, "sheet": sheet}
        if target.max_row > STYLE_SAMPLE_LIMIT:
            result["warnings"] = [
                f"sample_row_styles 只覆盖前 {STYLE_SAMPLE_LIMIT} 行，"
                "超出部分用 excel_read 或自行打开核对"
            ]
        return result
    finally:
        workbook.close()


def _read_formulas(path: Path, sheet_name: str, min_row: int, max_row: int,
                   min_col: int, max_col: int, values_rows: list) -> list:
    if values_rows and any(
        isinstance(value, str) and value.startswith("=")
        for values in values_rows
        for value in values
    ):
        return values_rows
    formula_wb = _open(path, data_only=False)
    try:
        fws = formula_wb[sheet_name]
    except KeyError:
        raise common.ToolError(f"没有 sheet：{sheet_name}") from None
    try:
        result = []
        fformulas = list(fws.iter_rows(
            min_row=min_row, max_row=max_row,
            min_col=min_col, max_col=max_col,
            values_only=True,
        ))
        for offset, values in enumerate(values_rows):
            formulas = fformulas[offset] if offset < len(fformulas) else ()
            row = []
            for position, value in enumerate(values):
                if position < len(formulas) and isinstance(formulas[position], str) \
                        and formulas[position].startswith("="):
                    row.append({"formula": formulas[position], "value": value})
                else:
                    row.append(value)
            result.append(row)
        return result
    finally:
        formula_wb.close()


def _read_header_formulas(path: Path, sheet_name: str, header_row: int,
                           min_col: int, max_col: int, header_values) -> list:
    if any(
        isinstance(value, str) and value.startswith("=")
        for value in header_values
    ):
        return header_values
    formula_wb = _open(path, data_only=False)
    try:
        fws = formula_wb[sheet_name]
        return list(next(fws.iter_rows(
            min_row=header_row, max_row=header_row,
            min_col=min_col, max_col=max_col,
            values_only=True,
        ), ()))
    finally:
        formula_wb.close()


def excel_read(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    if "sheet" not in args:
        raise common.ToolError("缺少参数 sheet")
    selector = args.get("sheet")
    range_ref = common.opt_str(args, "range")
    header_row = args.get("header_row")
    if header_row is not None:
        if isinstance(header_row, bool) or not isinstance(header_row, int) or header_row < 1:
            raise common.ToolError("header_row 必须是从 1 开始的整数")
    columns = args.get("columns")
    if columns is not None:
        if not isinstance(columns, list) or not all(isinstance(c, str) for c in columns):
            raise common.ToolError("columns 必须是字符串数组")
        if header_row is None:
            raise common.ToolError("按列名读取时必须同时给 header_row")
    limit = common.opt_int(args, "limit", 5)
    offset = common.opt_int(args, "offset", 0)
    if limit < 0 or offset < 0:
        raise common.ToolError("limit 与 offset 不能为负数")
    data_only = common.opt_bool(args, "data_only", True)
    include_formulas = common.opt_bool(args, "include_formulas", False)
    formula_warning = None
    if include_formulas:
        if not data_only:
            raise common.ToolError("include_formulas 需要 data_only=true 同时读取公式与缓存值")
        formula_warning = "公式单元格返回 {formula, value}，value 为缓存值，未计算过的公式可能为空"

    workbook = _open(path, data_only=data_only)
    try:
        worksheet = _resolve_sheet(workbook, selector)
        if range_ref:
            min_col, min_row, max_col, max_row = _parse_range(range_ref)
        else:
            min_col, max_col = 1, worksheet.max_column
            min_row = header_row if header_row else 1
            max_row = worksheet.max_row

        if include_formulas:
            values_rows = list(worksheet.iter_rows(
                min_row=min_row, max_row=max_row,
                min_col=min_col, max_col=max_col,
                values_only=True,
            ))
            values_rows = [
                [_cell_value(value) for value in values]
                for row_number, values in enumerate(values_rows)
                if row_number >= offset
            ][:limit]
        else:
            values_rows = None

        if header_row is None:
            total_rows = max(0, max_row - min_row + 1)
            if values_rows is not None:
                rows = _read_formulas(
                    path, worksheet.title, min_row, max_row, min_col, max_col, values_rows
                )
            else:
                rows = []
                for row_number, values in enumerate(worksheet.iter_rows(
                    min_row=min_row,
                    max_row=max_row,
                    min_col=min_col,
                    max_col=max_col,
                    values_only=True,
                )):
                    if row_number < offset:
                        continue
                    if len(rows) >= limit:
                        break
                    rows.append([_cell_value(value) for value in values])
        else:
            data_start = header_row + 1
            total_rows = max(0, max_row - header_row)
            header_values = next(worksheet.iter_rows(
                min_row=header_row,
                max_row=header_row,
                min_col=min_col,
                max_col=max_col,
                values_only=True,
            ), ())
            if include_formulas:
                header_values = _read_header_formulas(
                    path, worksheet.title, header_row, min_col, max_col, header_values
                )
                header_values = [
                    {"formula": value, "value": _cell_value(value)}
                    if isinstance(value, str) and value.startswith("=")
                    else _cell_value(value)
                    for value in header_values
                ]
            headers = header_names([
                value.get("value") if isinstance(value, dict) else value
                for value in header_values
            ], min_col)
            seen = set()
            for name in headers:
                if name in seen:
                    raise common.ToolError(f"表头重复：{name}")
                seen.add(name)

            if columns:
                missing = [name for name in columns if name not in seen]
                if missing:
                    raise common.ToolError("表头中找不到列：" + "、".join(missing))

            if values_rows is not None:
                data_values = []
                for index, values in enumerate(values_rows):
                    row_index = min_row + index
                    if row_index < data_start:
                        continue
                    if row_index > max_row:
                        break
                    if len(data_values) < offset:
                        continue
                    if len(data_values) >= limit:
                        break
                    data_values.append(values)
                data_values = _read_formulas(
                    path, worksheet.title, data_start, max_row, min_col, max_col,
                    [
                        [_cell_value(value) for value in values]
                        for values in data_values
                    ],
                )
                rows = []
                for values in data_values:
                    mapping = dict(zip(headers, values))
                    if columns:
                        rows.append({name: mapping.get(name) for name in columns})
                    else:
                        rows.append({name: mapping.get(name) for name in headers})
            else:
                rows = []
                for row_number, values in enumerate(worksheet.iter_rows(
                    min_row=data_start,
                    max_row=max_row,
                    min_col=min_col,
                    max_col=max_col,
                    values_only=True,
                )):
                    if row_number < offset:
                        continue
                    if len(rows) >= limit:
                        break
                    mapping = dict(zip(headers, values))
                    if columns:
                        rows.append({
                            name: _cell_value(mapping.get(name)) for name in columns
                        })
                    else:
                        rows.append({
                            name: _cell_value(mapping.get(name)) for name in headers
                        })

        truncated = total_rows > offset + len(rows)
        result = {
            "path": str(path),
            "sheet": worksheet.title,
            "rows": rows,
            "total_rows": total_rows,
            "truncated": truncated,
        }
        if formula_warning:
            result["warnings"] = [formula_warning]
        return result
    finally:
        workbook.close()


def excel_profile(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    _ensure_xlsx(path)
    if "sheet" not in args:
        raise common.ToolError("缺少参数 sheet")
    selector = args.get("sheet")
    range_ref = common.opt_str(args, "range")
    has_header = common.opt_bool(args, "has_header", True)
    header_row = common.opt_int(args, "header_row", 1)
    max_rows = args.get("max_rows")
    if max_rows is not None:
        max_rows = common.opt_int(args, "max_rows", 0)
        if max_rows < 1:
            raise common.ToolError("max_rows 必须是正整数")

    workbook = _open(path, data_only=True)
    try:
        worksheet = _resolve_sheet(workbook, selector)
        if range_ref:
            min_col, min_row, max_col, max_row = _parse_range(range_ref)
        else:
            min_col, max_col = 1, worksheet.max_column
            min_row, max_row = 1, worksheet.max_row

        if has_header:
            if header_row < min_row or header_row > max_row:
                raise common.ToolError("header_row 不在统计范围内")
            header_values = next(worksheet.iter_rows(
                min_row=header_row,
                max_row=header_row,
                min_col=min_col,
                max_col=max_col,
                values_only=True,
            ), ())
            names = header_names(header_values, min_col)
            seen = set()
            for name in names:
                if name in seen:
                    raise common.ToolError(f"表头重复：{name}")
                seen.add(name)
            data_start = header_row + 1
        else:
            names = [
                get_column_letter(index)
                for index in range(min_col, max_col + 1)
            ]
            data_start = min_row

        column_stats = [
            {"name": name, "empty": 0, "types": {}, "distinct": 0}
            for name in names
        ]
        distinct_sets = [set() for _ in names]
        seen_rows = set()
        duplicate_rows = 0
        rows = 0
        for values in worksheet.iter_rows(
            min_row=data_start,
            max_row=max_row,
            min_col=min_col,
            max_col=max_col,
            values_only=True,
        ):
            if max_rows is not None and rows >= max_rows:
                raise common.ToolError(
                    f"统计行数超过 max_rows={max_rows}，请缩小 range 或放大 max_rows"
                )
            rows += 1
            for index, value in enumerate(values):
                if _is_empty(value):
                    column_stats[index]["empty"] += 1
                    continue
                kind = _profile_type(value)
                column_stats[index]["types"][kind] = (
                    column_stats[index]["types"].get(kind, 0) + 1
                )
                distinct_sets[index].add(_cell_value(value))
            key = tuple(_cell_value(value) for value in values)
            if key in seen_rows:
                duplicate_rows += 1
            else:
                seen_rows.add(key)

        for index, item in enumerate(column_stats):
            item["distinct"] = len(distinct_sets[index])

        return {
            "path": str(path),
            "sheet": worksheet.title,
            "range": (
                f"{get_column_letter(min_col)}{min_row}:"
                f"{get_column_letter(max_col)}{max_row}"
            ),
            "rows": rows,
            "columns": len(names),
            "column_stats": column_stats,
            "duplicate_rows": duplicate_rows,
        }
    finally:
        workbook.close()


def _profile_type(value) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, datetime):
        return "datetime"
    if isinstance(value, date):
        return "date"
    if isinstance(value, time):
        return "time"
    if isinstance(value, str):
        return "str"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    return "other"


def _is_empty(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")
