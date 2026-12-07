# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\cli\word\registry.py
# @Description: Word 工具 schema 与 handler 注册表。

from __future__ import annotations

from word.constants import (
    EDIT_OPERATIONS, EDIT_SCOPES, FILL_MODES, INSERT_POSITIONS,
)
from word.inspect import word_inspect
from word.create import word_create
from word.markdown import word_markdown
from word.template import word_fill_table
from word.template import word_fill_placeholders
from word.edit import word_edit
from word.insert_image import word_insert_image
from word.extract import word_extract_markdown


TOOLS = {
    "word_inspect": {
        "schema": {
            "name": "word_inspect",
            "description": "查看 docx 结构：样式、标题大纲、表格、节、页眉页脚与文档属性；默认不返回正文。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "docx 路径"},
                    "include_text": {
                        "type": "boolean",
                        "default": False,
                        "description": "是否附带段落文本",
                    },
                    "max_paragraphs": {
                        "type": "integer",
                        "default": 20,
                        "description": "附带文本时的段落上限",
                    },
                    "max_table_rows": {
                        "type": "integer",
                        "default": 5,
                        "description": "每张表返回的样例行数",
                    },
                },
                "required": ["path"],
            },
        },
        "handler": word_inspect,
    },
    "word_create": {
        "schema": {
            "name": "word_create",
            "description": "新建 docx：封面、标题、段落、列表、表格、代码、图片、分页与目录。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "output": {"type": "string", "description": "输出路径"},
                    "blocks": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "内容块数组",
                    },
                    "page": {"type": "object", "description": "纸张与页边距覆盖"},
                    "styles": {"type": "object", "description": "字体字号覆盖"},
                    "header": {"type": "string"},
                    "footer": {"type": "string"},
                    "page_number": {"type": "boolean", "default": False},
                    "properties": {"type": "object"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["output", "blocks"],
            },
        },
        "handler": word_create,
    },
    "word_markdown": {
        "schema": {
            "name": "word_markdown",
            "description": "把 Markdown 转成 docx，支持标题、段落、列表、表格、代码块、图片与引用。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "output": {"type": "string", "description": "输出路径"},
                    "markdown": {"type": "string", "description": "Markdown 文本"},
                    "page": {"type": "object"},
                    "styles": {"type": "object"},
                    "header": {"type": "string"},
                    "footer": {"type": "string"},
                    "page_number": {"type": "boolean", "default": False},
                    "properties": {"type": "object"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["output", "markdown"],
            },
        },
        "handler": word_markdown,
    },
    "word_fill_placeholders": {
        "schema": {
            "name": "word_fill_placeholders",
            "description": "替换 docx 正文、表格、页眉页脚中的占位符，默认形态 {{key}}。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "模板路径"},
                    "values": {"type": "object", "description": "键值对"},
                    "output": {"type": "string"},
                    "pattern": {"type": "string", "default": "{{key}}"},
                    "strict": {"type": "boolean", "default": False},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "values"],
            },
        },
        "handler": word_fill_placeholders,
    },
    "word_fill_table": {
        "schema": {
            "name": "word_fill_table",
            "description": "按序号或表头定位 docx 表格，替换或追加数据行，保留原型行样式与行高。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "模板路径"},
                    "table": {
                        "oneOf": [
                            {"type": "integer"},
                            {"type": "array", "items": {"type": "string"}},
                        ],
                        "description": "表格序号或表头文字数组",
                    },
                    "rows": {
                        "type": "array",
                        "items": {"type": "array"},
                        "description": "二维数组",
                    },
                    "output": {"type": "string"},
                    "mode": {
                        "type": "string",
                        "enum": list(FILL_MODES),
                        "default": "replace",
                    },
                    "header_rows": {"type": "integer", "default": 1},
                    "prototype_row": {"type": "integer"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "table", "rows"],
            },
        },
        "handler": word_fill_table,
    },
    "word_edit": {
        "schema": {
            "name": "word_edit",
            "description": "编辑已有 docx：替换正文或表格文字、按序号或文本插入删除段落、删除整张表格。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "operation": {
                        "type": "string",
                        "enum": list(EDIT_OPERATIONS),
                    },
                    "find": {"type": "string", "description": "replace 要查找的文本"},
                    "replace": {"type": "string", "description": "replace 的替换文本，按字面写入"},
                    "regex": {"type": "boolean", "default": False, "description": "仅 replace"},
                    "case_sensitive": {"type": "boolean", "default": True, "description": "仅 replace"},
                    "scope": {
                        "type": "string",
                        "enum": list(EDIT_SCOPES),
                        "default": "all",
                        "description": "仅 replace",
                    },
                    "selector": {
                        "oneOf": [{"type": "integer"}, {"type": "string"}],
                        "description": "仅 insert_paragraph / delete_paragraph：段落序号（从 0 开始）或段落文本",
                    },
                    "match": {
                        "type": "string",
                        "enum": ["exact", "contains"],
                        "default": "exact",
                        "description": "仅 insert_paragraph / delete_paragraph 的文本 selector：exact 为去首尾空白后全文匹配；contains 为包含匹配，命中多段时报错",
                    },
                    "position": {
                        "type": "string",
                        "enum": list(INSERT_POSITIONS),
                        "default": "after",
                        "description": "仅 insert_paragraph",
                    },
                    "text": {"type": "string", "description": "仅 insert_paragraph"},
                    "style": {"type": "string", "description": "仅 insert_paragraph"},
                    "table": {
                        "oneOf": [
                            {"type": "integer"},
                            {"type": "array", "items": {"type": "string"}},
                        ],
                        "description": "仅 delete_table：表格序号或表头文字数组",
                    },
                    "output": {"type": "string"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "operation"],
            },
        },
        "handler": word_edit,
    },
    "word_insert_image": {
        "schema": {
            "name": "word_insert_image",
            "description": "向已有 docx 追加图片，可带图注；支持文末追加或插到指定段落后。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "docx 路径"},
                    "image": {"type": "string", "description": "图片路径"},
                    "caption": {"type": "string", "description": "图注文字"},
                    "width_cm": {"type": "number", "default": 14.5, "description": "图片宽度（厘米）"},
                    "position": {
                        "type": "string",
                        "enum": ["end", "after"],
                        "default": "end",
                        "description": "end 追加到文末；after 插到 selector 段落后",
                    },
                    "selector": {
                        "oneOf": [{"type": "integer"}, {"type": "string"}],
                        "description": "position=after 时的段落序号（从 0 开始）或完整文本",
                    },
                    "output": {"type": "string"},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "image"],
            },
        },
        "handler": word_insert_image,
    },
    "word_extract_markdown": {
        "schema": {
            "name": "word_extract_markdown",
            "description": "把 docx 正文按文档顺序抽取为 Markdown 文件：标题、段落、列表与表格。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "output": {"type": "string", "description": "Markdown 输出路径"},
                    "include_tables": {"type": "boolean", "default": True},
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "output"],
            },
        },
        "handler": word_extract_markdown,
    },
}
