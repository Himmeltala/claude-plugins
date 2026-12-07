# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\word\constants.py
# @Description: Word 编辑操作、范围与插入位置常量。

from __future__ import annotations


EDIT_OPERATIONS = ("replace", "insert_paragraph", "delete_paragraph", "delete_table")


EDIT_SCOPES = ("all", "body", "tables", "headers_footers")


FILL_MODES = ("replace", "append")


INSERT_POSITIONS = ("before", "after")
