# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\excel\edit.py
# @Description: 编辑工作簿：sheet 增删改复制与行列插删。

from __future__ import annotations
from openpyxl.utils.cell import column_index_from_string

import common
from excel.constants import SHEET_OPERATIONS
from excel.shared import _open, _ensure_xlsx, _resolve_sheet, check_lossy


def _require_positive_int(args: dict, key: str, default=None) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise common.ToolError(f"参数 {key} 必须是从 1 开始的整数")
    return value


def _column_index(at) -> int:
    if isinstance(at, bool):
        raise common.ToolError("参数 at 必须是列字母或从 1 开始的整数")
    if isinstance(at, int):
        if at < 1:
            raise common.ToolError("列号必须从 1 开始")
        return at
    if isinstance(at, str) and at:
        try:
            return column_index_from_string(at.strip().upper())
        except ValueError as exc:
            raise common.ToolError(f"列字母不正确：{at}") from exc
    raise common.ToolError("参数 at 必须是列字母或从 1 开始的整数")


def _structure_warnings(worksheet) -> list:
    warnings = []
    merged = len(worksheet.merged_cells.ranges)
    if merged:
        warnings.append(
            f"存在 {merged} 个合并区域，openpyxl 不会随行列插入或删除调整，请人工核对"
        )
    formulas = 0
    for row in worksheet.iter_rows(values_only=True):
        for value in row:
            if isinstance(value, str) and value.startswith("="):
                formulas += 1
    if formulas:
        warnings.append(f"存在 {formulas} 个公式，openpyxl 不会重写引用")
    tables = len(worksheet.tables)
    if tables:
        warnings.append(f"存在 {tables} 个表格对象，行列调整后数据范围可能失效")
    conditional = len(worksheet.conditional_formatting)
    if conditional:
        warnings.append(f"存在 {conditional} 条条件格式，引用区域不会自动调整")
    return warnings


SHEET_STRUCTURE_OPERATIONS = SHEET_OPERATIONS[:4]
SHEET_GRID_OPERATIONS = SHEET_OPERATIONS[4:]


def _edit_sheet_structure(workbook, args: dict, operation: str) -> str:
    if operation == "add_sheet":
        name = common.require_str(args, "name")
        if name in workbook.sheetnames:
            raise common.ToolError(f"sheet 名称重复：{name}")
        index = args.get("index")
        if index is None:
            index = len(workbook.sheetnames)
        if isinstance(index, bool) or not isinstance(index, int):
            raise common.ToolError("参数 index 必须是整数")
        if index < 0 or index > len(workbook.sheetnames):
            raise common.ToolError("index 超出范围")
        return workbook.create_sheet(title=name, index=index).title
    worksheet = _resolve_sheet(workbook, args.get("sheet"))
    if operation == "rename_sheet":
        new_name = common.require_str(args, "new_name")
        if new_name != worksheet.title and new_name in workbook.sheetnames:
            raise common.ToolError(f"sheet 名称重复：{new_name}")
        worksheet.title = new_name
        return new_name
    if operation == "copy_sheet":
        new_name = common.require_str(args, "new_name")
        if new_name in workbook.sheetnames:
            raise common.ToolError(f"sheet 名称重复：{new_name}")
        workbook.copy_worksheet(worksheet).title = new_name
        return new_name
    if len(workbook.sheetnames) <= 1:
        raise common.ToolError("不能删除最后一个 sheet")
    name = worksheet.title
    workbook.remove(worksheet)
    return name


def _edit_sheet_grid(workbook, args: dict, operation: str, warnings: list):
    worksheet = _resolve_sheet(workbook, args.get("sheet"))
    count = _require_positive_int(args, "count", 1)
    if operation in ("insert_rows", "delete_rows"):
        at = _require_positive_int(args, "at")
        if operation == "insert_rows":
            if at > worksheet.max_row + 1:
                raise common.ToolError(f"行号超出范围：{at}")
            worksheet.insert_rows(at, count)
        else:
            if at + count - 1 > worksheet.max_row:
                raise common.ToolError(f"删除行超出范围：{at} 起 {count} 行")
            worksheet.delete_rows(at, count)
    else:
        at = _column_index(args.get("at"))
        if operation == "insert_columns":
            if at > worksheet.max_column + 1:
                raise common.ToolError(f"列号超出范围：{at}")
            worksheet.insert_cols(at, count)
        else:
            if at + count - 1 > worksheet.max_column:
                raise common.ToolError(f"删除列超出范围：{at} 起 {count} 列")
            worksheet.delete_cols(at, count)
    warnings.extend(_structure_warnings(worksheet))
    return worksheet.title, count


def excel_edit(args: dict) -> dict:
    target = common.resolve_target(args)
    path, output, backup = target.path, target.output, target.backup
    _ensure_xlsx(path)
    operation = common.require_str(args, "operation")
    if operation not in SHEET_OPERATIONS:
        raise common.ToolError("不支持的 operation：" + operation)
    force_loss = common.opt_bool(args, "force_loss", False)

    warnings = check_lossy(path, force_loss)
    workbook = _open(path)
    try:
        if operation in SHEET_STRUCTURE_OPERATIONS:
            sheet_name = _edit_sheet_structure(workbook, args, operation)
            affected = 1
        else:
            sheet_name, affected = _edit_sheet_grid(workbook, args, operation, warnings)

        common.atomic_save(output, backup, lambda temp: workbook.save(str(temp)))
        return {
            "path": str(path),
            "output": str(output),
            "operation": operation,
            "sheet": sheet_name,
            "affected": affected,
            "warnings": warnings,
        }
    finally:
        workbook.close()
