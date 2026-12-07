# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\cli\excel\registry.py
# @Description: Excel 工具 schema 与 handler 注册表。

from __future__ import annotations

from excel.constants import (
    BORDER_STYLES, HORIZONTAL_ALIGNMENTS, SHEET_OPERATIONS, VERTICAL_ALIGNMENTS,
)
from excel.inspect import excel_inspect
from excel.inspect import excel_read
from excel.inspect import excel_profile
from excel.create import excel_create
from excel.write import excel_write_rows
from excel.write import excel_write_range
from excel.edit import excel_edit
from excel.csv import excel_export_csv
from excel.csv import excel_import_csv
from excel.format import excel_format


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
                    "include_formulas": {
                        "type": "boolean",
                        "default": False,
                        "description": "公式单元格返回 {formula, value}，value 为缓存值；需要 data_only=true",
                    },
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
                        "enum": list(SHEET_OPERATIONS),
                    },
                    "sheet": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                    },
                    "name": {"type": "string", "description": "仅 add_sheet：新名称"},
                    "new_name": {"type": "string", "description": "仅 rename_sheet / copy_sheet：新名称"},
                    "index": {"type": "integer", "description": "仅 add_sheet：插入位置，从 0 开始"},
                    "at": {
                        "oneOf": [{"type": "string"}, {"type": "integer"}],
                        "description": "仅行列操作：位置；行从 1 开始，列可用字母或整数",
                    },
                    "count": {"type": "integer", "default": 1, "description": "仅行列操作"},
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
                    "max_rows": {
                        "type": "integer",
                        "description": "导出行数上限，超出即报错；默认不限",
                    },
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
                        "enum": list(HORIZONTAL_ALIGNMENTS),
                    },
                    "vertical": {
                        "type": "string",
                        "enum": list(VERTICAL_ALIGNMENTS),
                    },
                    "wrap_text": {"type": "boolean"},
                    "border": {
                        "type": "string",
                        "enum": list(BORDER_STYLES),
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
                    "max_rows": {
                        "type": "integer",
                        "description": "统计行数上限，超出即报错；默认不限",
                    },
                },
                "required": ["path", "sheet"],
            },
        },
        "handler": excel_profile,
    },
}
