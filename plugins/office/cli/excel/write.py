# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\excel\write.py
# @Description: 按模板表头写数据行，或从锚点写二维区域。

from __future__ import annotations
from copy import copy

from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import coordinate_to_tuple

import common
from excel.shared import (
    _open, _ensure_xlsx, _resolve_sheet, _cell_value, check_lossy, _row_values,
    header_names,
)


def _find_header(worksheet, names: list, header_rows: int):
    limit = min(30, worksheet.max_row)
    for row_index in range(1, limit + 1):
        texts = [
            str(value).strip()
            for value in _row_values(worksheet, row_index)
            if value is not None
        ]
        if all(name in texts for name in names):
            first = row_index - header_rows + 1
            if first < 1:
                raise common.ToolError(
                    f"表头末行在第 {row_index} 行，按 header_rows={header_rows} 会超出表格顶部"
                )
            return first, row_index
    preview = [
        [_cell_value(value) for value in _row_values(worksheet, row_index)]
        for row_index in range(1, min(3, worksheet.max_row) + 1)
    ]
    raise common.ToolError(
        "找不到表头行：" + "、".join(names) + "；前 3 行：" + str(preview)
    )


def _header_map(worksheet, header_end: int, warnings: list) -> dict:
    header_map = {}
    names = header_names(_row_values(worksheet, header_end))
    for index, name in enumerate(names, start=1):
        if name in header_map:
            warnings.append(f"表头重复：{name}，按第一列写入")
        else:
            header_map[name] = index
    return header_map


def _write_columns(worksheet, rows: list, kinds: set, columns_arg, header_map: dict) -> list:
    if columns_arg:
        data_columns = []
        for name in columns_arg:
            if name not in header_map:
                raise common.ToolError(f"表头中找不到列：{name}")
            data_columns.append((name, header_map[name]))
        return data_columns
    if kinds == {True}:
        data_columns = []
        for name in rows[0].keys():
            if name not in header_map:
                raise common.ToolError(f"表头中找不到列：{name}")
            data_columns.append((name, header_map[name]))
        return data_columns
    longest = max(len(row) for row in rows if isinstance(row, list))
    width = max(worksheet.max_column, longest)
    return [(get_column_letter(index), index) for index in range(1, width + 1)]


def _prototype_style(worksheet, prototype_row: int, data_columns: list):
    style_columns = max([worksheet.max_column] + [column for _, column in data_columns])
    styles = {
        column: copy(worksheet.cell(prototype_row, column)._style)
        for column in range(1, style_columns + 1)
    }
    return styles, worksheet.row_dimensions[prototype_row].height


def _clear_data_rows(worksheet, start_row: int, warnings: list) -> int:
    if start_row > worksheet.max_row:
        return 0
    last_row = worksheet.max_row
    cleared = last_row - start_row + 1
    for merged in list(worksheet.merged_cells.ranges):
        if merged.max_row >= start_row and merged.min_row <= last_row:
            warnings.append(f"清空数据行时涉及合并区域 {merged}")
    worksheet.delete_rows(start_row, cleared)
    return cleared


def _fill_data_rows(
    worksheet, rows: list, data_columns: list, start_row: int, prototype_styles: dict,
    prototype_height, dict_rows: bool, as_text: bool, warnings: list,
) -> None:
    if worksheet.max_row >= start_row and any(
        value is not None
        for value in _row_values(worksheet, start_row)
    ):
        warnings.append(
            f"第 {start_row} 行起存在既有数据，已就地覆盖；保留旧数据请传 start_row 指到末尾之后，或用 clear_existing"
        )
    for offset, row in enumerate(rows):
        row_index = start_row + offset
        if dict_rows:
            missing = [name for name, _ in data_columns if name not in row]
            if missing:
                warnings.append(f"第 {row_index} 行缺少键：{'、'.join(missing)}")
        elif len(row) > len(data_columns):
            warnings.append(
                f"第 {row_index} 行有 {len(row)} 列，超出 {len(data_columns)} 列，多余值已忽略"
            )

        for position, (name, column) in enumerate(data_columns):
            if dict_rows:
                value = row.get(name)
            else:
                value = row[position] if position < len(row) else None
            if as_text and value is not None and not isinstance(value, str):
                value = str(value)
            cell = worksheet.cell(row_index, column)
            if column in prototype_styles:
                cell._style = copy(prototype_styles[column])
            cell.value = value
            if as_text:
                cell.number_format = "@"
        if prototype_height is not None:
            worksheet.row_dimensions[row_index].height = prototype_height


def _write_settings(args: dict) -> dict:
    if "sheet" not in args:
        raise common.ToolError("缺少参数 sheet")
    rows = common.require_list(args, "rows")
    if not all(isinstance(row, (dict, list)) for row in rows):
        raise common.ToolError("rows 的每个元素必须是对象或数组")
    kinds = {isinstance(row, dict) for row in rows}
    if len(kinds) > 1:
        raise common.ToolError("rows 不能混用对象与数组")

    columns_arg = args.get("columns")
    if columns_arg is not None:
        if not isinstance(columns_arg, list) or not all(
            isinstance(name, str) for name in columns_arg
        ):
            raise common.ToolError("columns 必须是字符串数组")
    header_match = args.get("header_match")
    if header_match is not None:
        if not isinstance(header_match, list) or not all(
            isinstance(name, str) for name in header_match
        ):
            raise common.ToolError("header_match 必须是字符串数组")
    header_rows = common.opt_int(args, "header_rows", 1)
    if header_rows < 1:
        raise common.ToolError("header_rows 必须大于 0")
    header_row = common.opt_int(args, "header_row", 1)
    if header_row < 1:
        raise common.ToolError("header_row 必须从 1 开始")
    return {
        "selector": args.get("sheet"), "rows": rows, "kinds": kinds,
        "columns_arg": columns_arg, "header_match": header_match,
        "header_rows": header_rows, "header_row": header_row,
        "clear_existing": common.opt_bool(args, "clear_existing", False),
        "as_text": common.opt_bool(args, "as_text", False),
        "force_loss": common.opt_bool(args, "force_loss", False),
    }


def _row_positions(args: dict, worksheet, header_end: int):
    start_row_arg = args.get("start_row")
    if start_row_arg is not None:
        if isinstance(start_row_arg, bool) or not isinstance(start_row_arg, int):
            raise common.ToolError("start_row 必须是整数")
        start_row = start_row_arg
    else:
        start_row = header_end + 1
    if start_row <= header_end:
        raise common.ToolError("start_row 必须大于表头末行")

    prototype_row_arg = args.get("prototype_row")
    if prototype_row_arg is not None:
        if isinstance(prototype_row_arg, bool) or not isinstance(prototype_row_arg, int):
            raise common.ToolError("prototype_row 必须是整数")
        if prototype_row_arg < 1 or prototype_row_arg > worksheet.max_row:
            raise common.ToolError(f"prototype_row 超出范围：{prototype_row_arg}")
        return start_row, prototype_row_arg
    if start_row <= worksheet.max_row:
        return start_row, start_row
    return start_row, header_end


def excel_write_rows(args: dict) -> dict:
    target = common.resolve_target(args)
    path, output, backup = target.path, target.output, target.backup
    _ensure_xlsx(path)
    settings = _write_settings(args)
    warnings = check_lossy(path, settings["force_loss"])
    workbook = _open(path)
    try:
        worksheet = _resolve_sheet(workbook, settings["selector"])
        if settings["header_match"]:
            _, header_end = _find_header(
                worksheet, settings["header_match"], settings["header_rows"]
            )
        else:
            header_end = settings["header_row"] + settings["header_rows"] - 1

        header_map = _header_map(worksheet, header_end, warnings)
        data_columns = _write_columns(
            worksheet, settings["rows"], settings["kinds"],
            settings["columns_arg"], header_map,
        )
        start_row, prototype_row = _row_positions(args, worksheet, header_end)
        prototype_styles, prototype_height = _prototype_style(
            worksheet, prototype_row, data_columns
        )
        cleared_rows = (
            _clear_data_rows(worksheet, start_row, warnings)
            if settings["clear_existing"] else 0
        )
        _fill_data_rows(
            worksheet, settings["rows"], data_columns, start_row, prototype_styles,
            prototype_height, settings["kinds"] == {True}, settings["as_text"], warnings,
        )

        common.atomic_save(output, backup, lambda temp: workbook.save(str(temp)))
        return {
            "path": str(path),
            "output": str(output),
            "sheet": worksheet.title,
            "header_row": header_end,
            "rows_written": len(settings["rows"]),
            "cleared_rows": cleared_rows,
            "warnings": warnings,
        }
    finally:
        workbook.close()


def excel_write_range(args: dict) -> dict:
    target = common.resolve_target(args)
    path, output, backup = target.path, target.output, target.backup
    _ensure_xlsx(path)
    if "sheet" not in args:
        raise common.ToolError("缺少参数 sheet")
    selector = args.get("sheet")
    anchor = common.require_str(args, "anchor").strip().upper()
    rows = common.require_list(args, "rows")
    for row in rows:
        if not isinstance(row, list):
            raise common.ToolError("rows 的每个元素必须是数组")
    as_text = common.opt_bool(args, "as_text", False)
    force_loss = common.opt_bool(args, "force_loss", False)

    try:
        anchor_row, anchor_column = coordinate_to_tuple(anchor)
    except Exception as exc:
        raise common.ToolError(f"锚点格式不正确：{anchor}") from exc

    warnings = check_lossy(path, force_loss)
    formulas = sum(
        1
        for row in rows
        for value in row
        if isinstance(value, str) and value.startswith("=")
    )
    if formulas and not as_text:
        warnings.append(
            f"写入 {formulas} 个公式；openpyxl 不计算公式，打开文件前缓存值仍为旧值"
        )
    workbook = _open(path)
    try:
        worksheet = _resolve_sheet(workbook, selector)
        for row_offset, row in enumerate(rows):
            for column_offset, value in enumerate(row):
                if as_text and value is not None and not isinstance(value, str):
                    value = str(value)
                cell = worksheet.cell(
                    anchor_row + row_offset,
                    anchor_column + column_offset,
                )
                cell.value = value
                if as_text:
                    cell.number_format = "@"

        common.atomic_save(output, backup, lambda temp: workbook.save(str(temp)))
        return {
            "path": str(path),
            "output": str(output),
            "sheet": worksheet.title,
            "anchor": anchor,
            "rows_written": len(rows),
            "warnings": warnings,
        }
    finally:
        workbook.close()
