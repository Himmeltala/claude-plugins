# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\cli\excel\format.py
# @Description: 给区域写入字体、填充、边框、对齐与行列尺寸。

from __future__ import annotations
import re
from copy import copy

from openpyxl.styles import Border, PatternFill, Side
from openpyxl.utils import get_column_letter

import common
from excel.constants import (
    BORDER_STYLES, HORIZONTAL_ALIGNMENTS, STYLE_KEYS, VERTICAL_ALIGNMENTS,
)
from excel.shared import _open, _ensure_xlsx, check_lossy, _resolve_sheet, _parse_range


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
    target = common.resolve_target(args)
    path, output, backup = target.path, target.output, target.backup
    _ensure_xlsx(path)
    selector = args.get("sheet")
    range_ref = common.require_str(args, "range")
    min_col, min_row, max_col, max_row = _parse_range(range_ref)
    provided = [key for key in STYLE_KEYS if args.get(key) is not None]
    if not provided:
        raise common.ToolError("至少需要一个样式参数：" + "、".join(STYLE_KEYS))
    force_loss = common.opt_bool(args, "force_loss", False)

    horizontal = _choice(args, "horizontal", HORIZONTAL_ALIGNMENTS) \
        if args.get("horizontal") is not None else None
    vertical = _choice(args, "vertical", VERTICAL_ALIGNMENTS) \
        if args.get("vertical") is not None else None
    border_style = _choice(args, "border", BORDER_STYLES) \
        if args.get("border") is not None else None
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
