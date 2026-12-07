# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\excel\csv.py
# @Description: 工作簿与 CSV、TSV 的导入导出。

from __future__ import annotations
import csv
import io
import re
from datetime import date, datetime, time

from openpyxl import Workbook

import common
from excel.shared import _open, _ensure_xlsx, _resolve_sheet, check_lossy


def _csv_value(value):
    if value is None:
        return ""
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return value


def _require_encoding(args: dict, default: str) -> str:
    encoding = common.opt_str(args, "encoding", default)
    try:
        "".encode(encoding)
    except LookupError as exc:
        raise common.ToolError(f"不支持的编码：{encoding}") from exc
    return encoding


def _require_delimiter(args: dict) -> str:
    delimiter = common.opt_str(args, "delimiter", ",")
    if len(delimiter) != 1:
        raise common.ToolError("delimiter 必须是单个字符")
    return delimiter


def excel_export_csv(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    _ensure_xlsx(path)
    output = common.expand_path(common.require_str(args, "output"))
    selector = args.get("sheet")
    encoding = _require_encoding(args, "utf-8-sig")
    delimiter = _require_delimiter(args)
    data_only = common.opt_bool(args, "data_only", False)
    backup = common.opt_bool(args, "backup", True)
    max_rows = args.get("max_rows")
    if max_rows is not None:
        max_rows = common.opt_int(args, "max_rows", 0)
        if max_rows < 1:
            raise common.ToolError("max_rows 必须是正整数")

    workbook = _open(path, data_only=data_only)
    try:
        worksheet = _resolve_sheet(workbook, selector)
        warnings = []
        formulas = 0
        for row in worksheet.iter_rows(values_only=True):
            for value in row:
                if isinstance(value, str) and value.startswith("="):
                    formulas += 1
        if formulas:
            if data_only:
                warnings.append(
                    f"存在 {formulas} 个公式，CSV 取缓存值，未计算过的单元格可能为空"
                )
            else:
                warnings.append(f"存在 {formulas} 个公式，CSV 按公式文本导出")
        export_rows = worksheet.max_row
        if max_rows is not None and worksheet.max_row > max_rows:
            raise common.ToolError(
                f"导出行数 {worksheet.max_row} 超过 max_rows={max_rows}，"
                "请缩小范围或放大 max_rows"
            )

        def writer(temp):
            with open(temp, "w", newline="", encoding=encoding) as stream:
                csv_writer = csv.writer(stream, delimiter=delimiter)
                for values in worksheet.iter_rows(
                    min_row=1,
                    max_row=export_rows,
                    min_col=1,
                    max_col=worksheet.max_column,
                    values_only=True,
                ):
                    csv_writer.writerow([_csv_value(value) for value in values])

        common.atomic_save(output, backup, writer)
        return {
            "path": str(path),
            "output": str(output),
            "sheet": worksheet.title,
            "rows_written": export_rows,
            "columns": worksheet.max_column,
            "warnings": warnings,
        }
    finally:
        workbook.close()


def _infer_csv_value(value: str):
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    return value


def excel_import_csv(args: dict) -> dict:
    input_path = common.expand_path(common.require_str(args, "input"))
    output = common.expand_path(common.require_str(args, "output"))
    _ensure_xlsx(output)
    if not input_path.is_file():
        raise common.ToolError(f"文件不存在：{input_path}")
    sheet_name = common.opt_str(args, "sheet") or input_path.stem
    encoding = _require_encoding(args, "utf-8-sig")
    delimiter = _require_delimiter(args)
    as_text = common.opt_bool(args, "as_text", True)
    backup = common.opt_bool(args, "backup", True)
    force_loss = common.opt_bool(args, "force_loss", False)

    raw = input_path.read_bytes()
    candidates = [encoding]
    if encoding.lower() not in ("gb18030", "gbk"):
        candidates.append("gb18030")
    decoded = None
    used_encoding = None
    for candidate in candidates:
        try:
            decoded = raw.decode(candidate)
        except UnicodeDecodeError:
            continue
        used_encoding = candidate
        break
    if decoded is None:
        raise common.ToolError(
            "无法解码 CSV，请显式指定 encoding：" + "、".join(candidates)
        )

    bom_warnings = []
    if "\ufeff" in decoded:
        decoded = decoded.lstrip("\ufeff")
        bom_warnings.append(
            f"文件开头含 BOM，已按 {used_encoding} 解码并剥离；"
            "若内容乱码请显式指定 encoding"
        )

    rows = list(csv.reader(io.StringIO(decoded), delimiter=delimiter))
    if not rows or not any(any(cell for cell in row) for row in rows):
        raise common.ToolError("CSV 为空")
    columns = max(len(row) for row in rows)

    warnings = list(bom_warnings)
    if output.exists():
        warnings.extend(check_lossy(output, force_loss))
        workbook = _open(output)
        if sheet_name in workbook.sheetnames:
            workbook.close()
            raise common.ToolError(f"sheet 名称重复：{sheet_name}")
        try:
            worksheet = workbook.create_sheet(title=sheet_name)
        except ValueError as exc:
            workbook.close()
            raise common.ToolError(f"sheet 名称不合法：{sheet_name}") from exc
    else:
        workbook = Workbook()
        worksheet = workbook.active
        try:
            worksheet.title = sheet_name
        except ValueError as exc:
            workbook.close()
            raise common.ToolError(f"sheet 名称不合法：{sheet_name}") from exc

    try:
        for row_index, row in enumerate(rows, start=1):
            for column_index in range(1, columns + 1):
                value = row[column_index - 1] if column_index - 1 < len(row) else ""
                cell = worksheet.cell(row_index, column_index)
                cell.value = value if as_text else _infer_csv_value(value)
                if as_text:
                    cell.number_format = "@"
        common.atomic_save(output, backup, lambda temp: workbook.save(str(temp)))
        return {
            "input": str(input_path),
            "output": str(output),
            "sheet": worksheet.title,
            "rows_written": len(rows),
            "columns": columns,
            "encoding": used_encoding,
            "warnings": warnings,
        }
    finally:
        workbook.close()
