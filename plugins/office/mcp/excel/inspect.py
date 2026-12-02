from __future__ import annotations
from datetime import date, datetime, time

from openpyxl.utils import get_column_letter

import common
from excel.shared import _open, _cell_value, _resolve_sheet, _parse_range, _ensure_xlsx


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

        sheet = {
            "name": target.title,
            "sample_rows": samples,
            "column_widths": widths,
            "freeze_panes": target.freeze_panes,
            "truncated_columns": target.max_column > 50,
        }
        return {"path": str(path), "sheets": sheets, "sheet": sheet}
    finally:
        workbook.close()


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

    workbook = _open(path, data_only=data_only)
    try:
        worksheet = _resolve_sheet(workbook, selector)
        if range_ref:
            min_col, min_row, max_col, max_row = _parse_range(range_ref)
        else:
            min_col, max_col = 1, worksheet.max_column
            min_row = header_row if header_row else 1
            max_row = worksheet.max_row

        if header_row is None:
            total_rows = max(0, max_row - min_row + 1)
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
            header_values = next(worksheet.iter_rows(
                min_row=header_row,
                max_row=header_row,
                min_col=min_col,
                max_col=max_col,
                values_only=True,
            ), ())
            headers = []
            seen = set()
            for index, value in enumerate(header_values):
                if value is None or str(value).strip() == "":
                    name = get_column_letter(min_col + index)
                else:
                    name = str(value).strip()
                if name in seen:
                    raise common.ToolError(f"表头重复：{name}")
                seen.add(name)
                headers.append(name)

            if columns:
                missing = [name for name in columns if name not in seen]
                if missing:
                    raise common.ToolError("表头中找不到列：" + "、".join(missing))

            data_start = header_row + 1
            total_rows = max(0, max_row - header_row)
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
        return {
            "path": str(path),
            "sheet": worksheet.title,
            "rows": rows,
            "total_rows": total_rows,
            "truncated": truncated,
        }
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
            names = []
            seen = set()
            for index, value in enumerate(header_values):
                if _is_empty(value):
                    name = get_column_letter(min_col + index)
                else:
                    name = str(value).strip()
                if name in seen:
                    raise common.ToolError(f"表头重复：{name}")
                seen.add(name)
                names.append(name)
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
