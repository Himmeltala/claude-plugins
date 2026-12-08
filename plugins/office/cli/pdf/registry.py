# @Author: Himmeltala
# @Date: 2026-12-08 13:39:33
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-08 13:39:33
# @FilePath: \plugins\office\cli\pdf\registry.py
# @Description: PDF 工具 schema 与 handler 注册表。

from __future__ import annotations

from pdf.extract import pdf_extract_markdown


TOOLS = {
    "pdf_extract_markdown": {
        "schema": {
            "name": "pdf_extract_markdown",
            "description": "把 PDF 按页顺序抽取为 Markdown 文件，保留页码注释、标题层级与表格；扫描件不支持，需先 OCR。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "PDF 路径"},
                    "output": {"type": "string", "description": "Markdown 输出路径"},
                    "password": {"type": "string", "description": "加密 PDF 的打开密码"},
                    "include_tables": {
                        "type": "boolean",
                        "default": True,
                        "description": "是否把表格转为 Markdown 表格",
                    },
                    "page_markers": {
                        "type": "boolean",
                        "default": True,
                        "description": "是否在每页前插入 <!-- page N --> 注释",
                    },
                    "backup": {"type": "boolean", "default": True},
                },
                "required": ["path", "output"],
            },
        },
        "handler": pdf_extract_markdown,
    },
}
