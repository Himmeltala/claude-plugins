from __future__ import annotations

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
}
