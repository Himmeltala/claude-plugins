# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\excel\constants.py
# @Description: Excel 编辑操作、边框与对齐枚举常量。

from __future__ import annotations


SHEET_OPERATIONS = (
    "add_sheet", "rename_sheet", "delete_sheet", "copy_sheet",
    "insert_rows", "delete_rows", "insert_columns", "delete_columns",
)


STYLE_KEYS = (
    "font_name", "font_size", "bold", "italic", "color", "fill",
    "number_format", "horizontal", "vertical", "wrap_text", "border",
    "column_width", "row_height",
)

HORIZONTAL_ALIGNMENTS = ("left", "center", "right")
VERTICAL_ALIGNMENTS = ("top", "center", "bottom")
BORDER_STYLES = ("thin", "medium", "thick", "double", "dashed", "dotted")
