from __future__ import annotations

import csv
import io
import re
import zipfile
from copy import copy
from datetime import date, datetime, time
from pathlib import Path
from xml.etree import ElementTree

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import (
    column_index_from_string,
    coordinate_to_tuple,
    range_boundaries,
)

import common

try:
    from PIL import Image  # noqa: F401
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

THIN_SIDE = Side(style="thin", color="BFBFBF")
CELL_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)


def _open(path, data_only: bool = False):
    if not path.is_file():
        raise common.ToolError(f"文件不存在：{path}")
    try:
        return load_workbook(str(path), data_only=data_only)
    except Exception as exc:
        raise common.ToolError(f"无法读取 xlsx：{exc}") from exc


def _cell_value(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _resolve_sheet(workbook, selector):
    if selector is None:
        return workbook.worksheets[0]
    if isinstance(selector, int) and not isinstance(selector, bool):
        if selector < 0 or selector >= len(workbook.worksheets):
            raise common.ToolError(
                f"sheet 序号超出范围：{selector}，共 {len(workbook.worksheets)} 个"
            )
        return workbook.worksheets[selector]
    if isinstance(selector, str):
        if selector not in workbook.sheetnames:
            raise common.ToolError(
                f"没有 sheet：{selector}，现有：{'、'.join(workbook.sheetnames)}"
            )
        return workbook[selector]
    raise common.ToolError("sheet 必须是名称或序号")


def _parse_range(ref: str):
    try:
        return range_boundaries(ref)
    except Exception as exc:
        raise common.ToolError(f"范围格式不正确：{ref}") from exc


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


def _ensure_xlsx(path: Path) -> None:
    if path.suffix.lower() != ".xlsx":
        raise common.ToolError(f"只支持 .xlsx 文件：{path.name}")


def detect_lossy_parts(path: Path) -> dict:
    path = Path(path)
    result = {"shapes": 0, "vba": False, "images": 0}
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            result["vba"] = "xl/vbaProject.bin" in names
            result["images"] = sum(1 for name in names if name.startswith("xl/media/"))
            for name in names:
                if not (name.startswith("xl/drawings/") and name.endswith(".xml")):
                    continue
                try:
                    root = ElementTree.fromstring(archive.read(name))
                except ElementTree.ParseError:
                    continue
                for element in root.iter():
                    if not isinstance(element.tag, str):
                        continue
                    local = element.tag.rsplit("}", 1)[-1]
                    if local in ("sp", "cxnSp", "graphicFrame"):
                        result["shapes"] += 1
    except zipfile.BadZipFile as exc:
        raise common.ToolError(f"不是有效的 xlsx：{exc}") from exc
    return result


def check_lossy(path: Path, force_loss: bool) -> list:
    parts = detect_lossy_parts(path)
    losses = []
    if parts["shapes"]:
        losses.append(f"形状或文本框 {parts['shapes']} 个")
    if parts["vba"]:
        losses.append("VBA 工程")
    if parts["images"] and not HAS_PILLOW:
        losses.append(f"图片 {parts['images']} 个（未安装 Pillow）")
    if losses and not force_loss:
        raise common.ToolError(
            "工作簿含无法保留的内容：" + "、".join(losses)
            + "；确认后可传 force_loss=true"
        )
    return losses if force_loss else []


def _row_values(worksheet, row_index: int) -> list:
    return list(next(
        worksheet.iter_rows(
            min_row=row_index,
            max_row=row_index,
            values_only=True,
        ),
        (),
    ))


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


def excel_write_rows(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    _ensure_xlsx(path)
    if "sheet" not in args:
        raise common.ToolError("缺少参数 sheet")
    selector = args.get("sheet")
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

    clear_existing = common.opt_bool(args, "clear_existing", False)
    as_text = common.opt_bool(args, "as_text", False)
    force_loss = common.opt_bool(args, "force_loss", False)
    backup = common.opt_bool(args, "backup", True)
    output_value = common.opt_str(args, "output")
    output = common.expand_path(output_value) if output_value else path

    warnings = check_lossy(path, force_loss)
    workbook = _open(path)
    try:
        worksheet = _resolve_sheet(workbook, selector)
        if header_match:
            _, header_end = _find_header(worksheet, header_match, header_rows)
        else:
            header_end = header_row + header_rows - 1

        header_values = _row_values(worksheet, header_end)
        header_map = {}
        headers = []
        for index, value in enumerate(header_values, start=1):
            if value is None or str(value).strip() == "":
                name = get_column_letter(index)
            else:
                name = str(value).strip()
            headers.append(name)
            if name in header_map:
                warnings.append(f"表头重复：{name}，按第一列写入")
            else:
                header_map[name] = index

        if columns_arg:
            data_columns = []
            for name in columns_arg:
                if name not in header_map:
                    raise common.ToolError(f"表头中找不到列：{name}")
                data_columns.append((name, header_map[name]))
        elif kinds == {True}:
            data_columns = []
            for name in rows[0].keys():
                if name not in header_map:
                    raise common.ToolError(f"表头中找不到列：{name}")
                data_columns.append((name, header_map[name]))
        else:
            longest = max(len(row) for row in rows if isinstance(row, list))
            width = max(worksheet.max_column, longest)
            data_columns = [
                (get_column_letter(index), index)
                for index in range(1, width + 1)
            ]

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
            prototype_row = prototype_row_arg
        elif start_row <= worksheet.max_row:
            prototype_row = start_row
        else:
            prototype_row = header_end

        style_columns = max(
            [worksheet.max_column] + [column for _, column in data_columns]
        )
        prototype_styles = {
            column: copy(worksheet.cell(prototype_row, column)._style)
            for column in range(1, style_columns + 1)
        }
        prototype_height = worksheet.row_dimensions[prototype_row].height

        cleared_rows = 0
        if clear_existing and start_row <= worksheet.max_row:
            last_row = worksheet.max_row
            cleared_rows = last_row - start_row + 1
            for merged in list(worksheet.merged_cells.ranges):
                if merged.max_row >= start_row and merged.min_row <= last_row:
                    warnings.append(f"清空数据行时涉及合并区域 {merged}")
            worksheet.delete_rows(start_row, cleared_rows)

        dict_rows = kinds == {True}
        for offset, row in enumerate(rows):
            row_index = start_row + offset
            if dict_rows:
                missing = [name for name, _ in data_columns if name not in row]
                if missing:
                    warnings.append(
                        f"第 {row_index} 行缺少键：{'、'.join(missing)}"
                    )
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

        common.atomic_save(output, backup, lambda temp: workbook.save(str(temp)))
        return {
            "path": str(path),
            "output": str(output),
            "sheet": worksheet.title,
            "header_row": header_end,
            "rows_written": len(rows),
            "cleared_rows": cleared_rows,
            "warnings": warnings,
        }
    finally:
        workbook.close()


def excel_write_range(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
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
    backup = common.opt_bool(args, "backup", True)
    output_value = common.opt_str(args, "output")
    output = common.expand_path(output_value) if output_value else path

    try:
        anchor_row, anchor_column = coordinate_to_tuple(anchor)
    except Exception as exc:
        raise common.ToolError(f"锚点格式不正确：{anchor}") from exc

    warnings = check_lossy(path, force_loss)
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


_SHEET_OPERATIONS = {
    "add_sheet", "rename_sheet", "delete_sheet", "copy_sheet",
    "insert_rows", "delete_rows", "insert_columns", "delete_columns",
}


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


def excel_edit(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    _ensure_xlsx(path)
    operation = common.require_str(args, "operation")
    if operation not in _SHEET_OPERATIONS:
        raise common.ToolError("不支持的 operation：" + operation)
    force_loss = common.opt_bool(args, "force_loss", False)
    backup = common.opt_bool(args, "backup", True)
    output_value = common.opt_str(args, "output")
    output = common.expand_path(output_value) if output_value else path

    warnings = check_lossy(path, force_loss)
    workbook = _open(path)
    try:
        if operation in ("add_sheet", "rename_sheet", "delete_sheet", "copy_sheet"):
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
                worksheet = workbook.create_sheet(title=name, index=index)
                sheet_name = worksheet.title
            elif operation == "rename_sheet":
                worksheet = _resolve_sheet(workbook, args.get("sheet"))
                sheet_name = worksheet.title
                new_name = common.require_str(args, "new_name")
                if new_name != sheet_name and new_name in workbook.sheetnames:
                    raise common.ToolError(f"sheet 名称重复：{new_name}")
                worksheet.title = new_name
                sheet_name = new_name
            elif operation == "copy_sheet":
                worksheet = _resolve_sheet(workbook, args.get("sheet"))
                new_name = common.require_str(args, "new_name")
                if new_name in workbook.sheetnames:
                    raise common.ToolError(f"sheet 名称重复：{new_name}")
                copied = workbook.copy_worksheet(worksheet)
                copied.title = new_name
                sheet_name = new_name
            else:
                worksheet = _resolve_sheet(workbook, args.get("sheet"))
                sheet_name = worksheet.title
                if len(workbook.sheetnames) <= 1:
                    raise common.ToolError("不能删除最后一个 sheet")
                workbook.remove(worksheet)
            affected = 1
        else:
            worksheet = _resolve_sheet(workbook, args.get("sheet"))
            sheet_name = worksheet.title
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
            affected = count
            warnings.extend(_structure_warnings(worksheet))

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

        def writer(temp):
            with open(temp, "w", newline="", encoding=encoding) as stream:
                csv_writer = csv.writer(stream, delimiter=delimiter)
                for values in worksheet.iter_rows(
                    min_row=1,
                    max_row=worksheet.max_row,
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
            "rows_written": worksheet.max_row,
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

    rows = list(csv.reader(io.StringIO(decoded), delimiter=delimiter))
    if not rows or not any(any(cell for cell in row) for row in rows):
        raise common.ToolError("CSV 为空")
    columns = max(len(row) for row in rows)

    warnings = []
    if output.exists():
        warnings = check_lossy(output, force_loss)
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


_STYLE_KEYS = (
    "font_name", "font_size", "bold", "italic", "color", "fill",
    "number_format", "horizontal", "vertical", "wrap_text", "border",
    "column_width", "row_height",
)


def _hex_color(value, key: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", value.strip()
    ):
        raise common.ToolError(f"参数 {key} 必须是 6 位或 8 位十六进制颜色")
    value = value.strip().upper()
    return value if len(value) == 8 else "FF" + value


def _positive_number(args: dict, key: str) -> float:
    value = args.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise common.ToolError(f"参数 {key} 必须是正数")
    return float(value)


def _choice(args: dict, key: str, allowed: tuple) -> str:
    value = common.opt_str(args, key)
    if value not in allowed:
        raise common.ToolError(
            f"参数 {key} 只能是：" + "、".join(allowed)
        )
    return value


def excel_format(args: dict) -> dict:
    path = common.expand_path(common.require_str(args, "path"))
    _ensure_xlsx(path)
    selector = args.get("sheet")
    range_ref = common.require_str(args, "range")
    min_col, min_row, max_col, max_row = _parse_range(range_ref)
    provided = [key for key in _STYLE_KEYS if args.get(key) is not None]
    if not provided:
        raise common.ToolError("至少需要一个样式参数：" + "、".join(_STYLE_KEYS))
    force_loss = common.opt_bool(args, "force_loss", False)
    backup = common.opt_bool(args, "backup", True)
    output_value = common.opt_str(args, "output")
    output = common.expand_path(output_value) if output_value else path

    horizontal = _choice(args, "horizontal", ("left", "center", "right")) \
        if args.get("horizontal") is not None else None
    vertical = _choice(args, "vertical", ("top", "center", "bottom")) \
        if args.get("vertical") is not None else None
    border_style = _choice(
        args, "border", ("thin", "medium", "thick", "double", "dashed", "dotted")
    ) if args.get("border") is not None else None
    color = _hex_color(args["color"], "color") if args.get("color") is not None else None
    fill = _hex_color(args["fill"], "fill") if args.get("fill") is not None else None
    font_name = common.opt_str(args, "font_name")
    font_size = _positive_number(args, "font_size") if args.get("font_size") is not None else None
    column_width = _positive_number(args, "column_width") if args.get("column_width") is not None else None
    row_height = _positive_number(args, "row_height") if args.get("row_height") is not None else None
    number_format = common.opt_str(args, "number_format")
    bold = common.opt_bool(args, "bold", False) if "bold" in args else None
    italic = common.opt_bool(args, "italic", False) if "italic" in args else None
    wrap_text = common.opt_bool(args, "wrap_text", False) if "wrap_text" in args else None
    font_changed = any(
        value is not None
        for value in (font_name, font_size, bold, italic, color)
    )

    warnings = check_lossy(path, force_loss)
    workbook = _open(path)
    try:
        worksheet = _resolve_sheet(workbook, selector)
        for row in worksheet.iter_rows(
            min_row=min_row, max_row=max_row,
            min_col=min_col, max_col=max_col,
        ):
            for cell in row:
                if font_changed:
                    font = copy(cell.font)
                    if font_name is not None:
                        font.name = font_name
                    if font_size is not None:
                        font.size = font_size
                    if bold is not None:
                        font.bold = bold
                    if italic is not None:
                        font.italic = italic
                    if color is not None:
                        font.color = color
                    cell.font = font
                if fill is not None:
                    cell.fill = PatternFill("solid", fgColor=fill)
                if number_format is not None:
                    cell.number_format = number_format
                if horizontal is not None or vertical is not None or wrap_text is not None:
                    alignment = copy(cell.alignment)
                    if horizontal is not None:
                        alignment.horizontal = horizontal
                    if vertical is not None:
                        alignment.vertical = vertical
                    if wrap_text is not None:
                        alignment.wrap_text = wrap_text
                    cell.alignment = alignment
                if border_style is not None:
                    side = Side(style=border_style)
                    cell.border = Border(
                        left=side, right=side, top=side, bottom=side
                    )

        if column_width is not None:
            for index in range(min_col, max_col + 1):
                worksheet.column_dimensions[get_column_letter(index)].width = column_width
        if row_height is not None:
            for index in range(min_row, max_row + 1):
                worksheet.row_dimensions[index].height = row_height

        common.atomic_save(output, backup, lambda temp: workbook.save(str(temp)))
        return {
            "path": str(path),
            "output": str(output),
            "sheet": worksheet.title,
            "cells": (max_row - min_row + 1) * (max_col - min_col + 1),
            "rows": max_row - min_row + 1,
            "columns": max_col - min_col + 1,
            "warnings": warnings,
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


TOOLS = {
    "excel_inspect": {
        "schema": {
            "name": "excel_inspect",
            "description": "查看 xlsx 结构：sheet 清单、维度、合并区域、列宽、图片与样例行。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "xlsx 路径"},
                    "sheet": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                        "description": "sheet 名称或序号，默认第一个",
                    },
                    "sample_rows": {"type": "integer", "default": 5},
                },
                "required": ["path"],
            },
        },
        "handler": excel_inspect,
    },
    "excel_read": {
        "schema": {
            "name": "excel_read",
            "description": "按区域或表头读取 xlsx 数据；默认只取 5 行样本。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "sheet": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                    },
                    "range": {"type": "string", "description": "如 A1:F200"},
                    "header_row": {"type": "integer"},
                    "columns": {"type": "array", "items": {"type": "string"}},
                    "limit": {"type": "integer", "default": 5},
                    "offset": {"type": "integer", "default": 0},
                    "data_only": {"type": "boolean", "default": True},
                },
                "required": ["path", "sheet"],
            },
        },
        "handler": excel_read,
    },
    "excel_create": {
        "schema": {
            "name": "excel_create",
            "description": "新建 xlsx：多 sheet、表头样式、列宽、冻结、筛选、合并与文本列。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "output": {"type": "string", "description": "输出路径"},
                    "sheets": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "sheet 规格数组",
                    },
                    "styles": {"type": "object"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["output", "sheets"],
            },
        },
        "handler": excel_create,
    },
    "excel_write_rows": {
        "schema": {
            "name": "excel_write_rows",
            "description": "按表头定位写入 xlsx 数据行，保留原型行样式与行高；写前检查无法保留的形状与宏。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "sheet": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                    },
                    "rows": {
                        "type": "array",
                        "items": {
                            "oneOf": [{"type": "array"}, {"type": "object"}]
                        },
                    },
                    "columns": {"type": "array", "items": {"type": "string"}},
                    "header_row": {"type": "integer", "default": 1},
                    "header_rows": {"type": "integer", "default": 1},
                    "header_match": {"type": "array", "items": {"type": "string"}},
                    "clear_existing": {"type": "boolean", "default": False},
                    "prototype_row": {"type": "integer"},
                    "start_row": {"type": "integer"},
                    "as_text": {"type": "boolean", "default": False},
                    "output": {"type": "string"},
                    "backup": {"type": "boolean", "default": True},
                    "force_loss": {"type": "boolean", "default": False},
                },
                "required": ["path", "sheet", "rows"],
            },
        },
        "handler": excel_write_rows,
    },
    "excel_write_range": {
        "schema": {
            "name": "excel_write_range",
            "description": "从锚点写入二维数组，只写值，不改样式与行列尺寸。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "sheet": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                    },
                    "anchor": {"type": "string", "description": "如 B2"},
                    "rows": {
                        "type": "array",
                        "items": {"type": "array"},
                    },
                    "as_text": {"type": "boolean", "default": False},
                    "output": {"type": "string"},
                    "backup": {"type": "boolean", "default": True},
                    "force_loss": {"type": "boolean", "default": False},
                },
                "required": ["path", "sheet", "anchor", "rows"],
            },
        },
        "handler": excel_write_range,
    },
    "excel_edit": {
        "schema": {
            "name": "excel_edit",
            "description": "编辑已有 xlsx 的结构：增删改复制 sheet、插入或删除行列；不能自动调整的合并区域与公式写入 warnings。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "operation": {
                        "type": "string",
                        "enum": [
                            "add_sheet", "rename_sheet", "delete_sheet", "copy_sheet",
                            "insert_rows", "delete_rows", "insert_columns", "delete_columns",
                        ],
                    },
                    "sheet": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                    },
                    "name": {"type": "string", "description": "add_sheet 的新名称"},
                    "new_name": {"type": "string", "description": "rename_sheet 或 copy_sheet 的新名称"},
                    "index": {"type": "integer", "description": "add_sheet 的插入位置，从 0 开始"},
                    "at": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                        "description": "行列操作的位置；行从 1 开始，列可用字母或整数",
                    },
                    "count": {"type": "integer", "default": 1},
                    "output": {"type": "string"},
                    "backup": {"type": "boolean", "default": True},
                    "force_loss": {"type": "boolean", "default": False},
                },
                "required": ["path", "operation"],
            },
        },
        "handler": excel_edit,
    },
    "excel_export_csv": {
        "schema": {
            "name": "excel_export_csv",
            "description": "把 xlsx 的指定 sheet 全量导出为 CSV 或 TSV。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "sheet": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                    },
                    "output": {"type": "string", "description": "CSV 输出路径"},
                    "encoding": {"type": "string", "default": "utf-8-sig"},
                    "delimiter": {"type": "string", "default": ","},
                    "data_only": {"type": "boolean", "default": False},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "sheet", "output"],
            },
        },
        "handler": excel_export_csv,
    },
    "excel_import_csv": {
        "schema": {
            "name": "excel_import_csv",
            "description": "把 CSV 或 TSV 导入为 xlsx 的新 sheet；默认按文本写入以保留前导零。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "input": {"type": "string", "description": "CSV 路径"},
                    "output": {"type": "string", "description": "xlsx 路径"},
                    "sheet": {"type": "string", "description": "目标 sheet 名，默认取文件名"},
                    "encoding": {"type": "string", "default": "utf-8-sig"},
                    "delimiter": {"type": "string", "default": ","},
                    "as_text": {"type": "boolean", "default": True},
                    "backup": {"type": "boolean", "default": True},
                    "force_loss": {"type": "boolean", "default": False},
                },
                "required": ["input", "output"],
            },
        },
        "handler": excel_import_csv,
    },
    "excel_format": {
        "schema": {
            "name": "excel_format",
            "description": "给已有 xlsx 的区域写格式：字体、填充、数字格式、对齐、边框、列宽与行高。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "sheet": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                    },
                    "range": {"type": "string", "description": "如 A1:C10"},
                    "font_name": {"type": "string"},
                    "font_size": {"type": "number"},
                    "bold": {"type": "boolean"},
                    "italic": {"type": "boolean"},
                    "color": {"type": "string", "description": "6 位或 8 位十六进制"},
                    "fill": {"type": "string", "description": "6 位或 8 位十六进制"},
                    "number_format": {"type": "string"},
                    "horizontal": {
                        "type": "string",
                        "enum": ["left", "center", "right"],
                    },
                    "vertical": {
                        "type": "string",
                        "enum": ["top", "center", "bottom"],
                    },
                    "wrap_text": {"type": "boolean"},
                    "border": {
                        "type": "string",
                        "enum": [
                            "thin", "medium", "thick", "double", "dashed", "dotted",
                        ],
                    },
                    "column_width": {"type": "number"},
                    "row_height": {"type": "number"},
                    "output": {"type": "string"},
                    "backup": {"type": "boolean", "default": True},
                    "force_loss": {"type": "boolean", "default": False},
                },
                "required": ["path", "sheet", "range"],
            },
        },
        "handler": excel_format,
    },
    "excel_profile": {
        "schema": {
            "name": "excel_profile",
            "description": "统计 xlsx 数据：行数、列数、每列空值数、类型计数、distinct 数与整行重复数；只回计数，不回具体值。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "sheet": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                    },
                    "range": {"type": "string", "description": "如 A1:F200"},
                    "header_row": {"type": "integer", "default": 1},
                    "has_header": {"type": "boolean", "default": True},
                },
                "required": ["path", "sheet"],
            },
        },
        "handler": excel_profile,
    },
}
