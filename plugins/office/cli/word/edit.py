# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\cli\word\edit.py
# @Description: 编辑已有文档：替换文字、插入删除段落、删除表格。

from __future__ import annotations
import re
import common
from word.constants import EDIT_SCOPES, INSERT_POSITIONS
from word.shared import (
    _open, _find_table, _iter_table_paragraphs, _iter_all_paragraphs, replace_spans,
)


def _scope_paragraphs(doc, scope: str):
    if scope == "body":
        return list(doc.paragraphs)
    if scope == "tables":
        result = []
        for table in doc.tables:
            result.extend(_iter_table_paragraphs(table))
        return result
    if scope == "headers_footers":
        result = []
        for section in doc.sections:
            for container in (section.header, section.footer):
                result.extend(container.paragraphs)
                for table in container.tables:
                    result.extend(_iter_table_paragraphs(table))
        return result
    if scope == "all":
        return list(_iter_all_paragraphs(doc))
    raise common.ToolError("scope 只能是 all、body、tables 或 headers_footers")


def _replace_paragraph_text(paragraph, regex, replacement: str) -> int:
    if not paragraph.runs:
        return 0
    full = "".join(run.text for run in paragraph.runs)
    matches = list(regex.finditer(full))
    if not matches:
        return 0
    if any(match.start() == match.end() for match in matches):
        raise common.ToolError("find 不能匹配空字符串，请改写正则")

    return replace_spans(paragraph, matches, lambda _: replacement)


def _find_body_paragraph(doc, selector):
    paragraphs = doc.paragraphs
    if isinstance(selector, int) and not isinstance(selector, bool):
        if selector < 0 or selector >= len(paragraphs):
            raise common.ToolError(
                f"段落序号超出范围：{selector}，共 {len(paragraphs)} 段"
            )
        return paragraphs[selector]
    if isinstance(selector, str):
        for paragraph in paragraphs:
            if paragraph.text.strip() == selector.strip():
                return paragraph
        raise common.ToolError(
            f"找不到文本匹配的段落：{selector}；多行段落无法全文匹配时，传 match=contains 按包含匹配，"
            "或改用段落序号"
        )
    raise common.ToolError("selector 必须是段落序号或完整文本")


def _edit_replace(doc, args: dict) -> int:
    find = common.require_str(args, "find")
    replacement = args.get("replace")
    if not isinstance(replacement, str):
        raise common.ToolError("参数 replace 必须是字符串")
    use_regex = common.opt_bool(args, "regex", False)
    case_sensitive = common.opt_bool(args, "case_sensitive", True)
    scope = common.opt_str(args, "scope", "all")
    if scope not in EDIT_SCOPES:
        raise common.ToolError("scope 只能是 all、body、tables 或 headers_footers")
    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        regex = re.compile(find if use_regex else re.escape(find), flags)
    except re.error as exc:
        raise common.ToolError(f"正则表达式不正确：{exc}") from exc
    changed = 0
    for paragraph in _scope_paragraphs(doc, scope):
        changed += _replace_paragraph_text(paragraph, regex, replacement)
    return changed


def _select_paragraph(doc, args: dict):
    selector = args.get("selector")
    match = common.opt_str(args, "match", "exact")
    if match not in ("exact", "contains"):
        raise common.ToolError("match 只能是 exact 或 contains")
    if isinstance(selector, int) and not isinstance(selector, bool):
        return _find_body_paragraph(doc, selector)
    if match == "contains":
        if not isinstance(selector, str) or not selector.strip():
            raise common.ToolError("match=contains 时 selector 必须是非空文本")
        paragraphs = doc.paragraphs
        hits = [
            (index, paragraph)
            for index, paragraph in enumerate(paragraphs)
            if selector.strip() in paragraph.text
        ]
        if not hits:
            raise common.ToolError(f"找不到包含该文本的段落：{selector}")
        if len(hits) > 1:
            raise common.ToolError(
                f"包含该文本的段落有 {len(hits)} 个，请提供更长的文本，或改用段落序号"
            )
        return hits[0][1]
    return _find_body_paragraph(doc, selector)


def _edit_insert_paragraph(doc, args: dict) -> int:
    text = common.require_str(args, "text")
    position = common.opt_str(args, "position", "after")
    if position not in INSERT_POSITIONS:
        raise common.ToolError("position 只能是 before 或 after")
    style = common.opt_str(args, "style")
    if style is not None and style not in [item.name for item in doc.styles]:
        raise common.ToolError(f"样式不存在：{style}")
    paragraph = _select_paragraph(doc, args)
    created = paragraph.insert_paragraph_before(text, style=style)
    if position == "after":
        paragraph._p.addnext(created._p)
    return 1


def _edit_delete_paragraph(doc, args: dict) -> int:
    paragraph = _select_paragraph(doc, args)
    paragraph._p.getparent().remove(paragraph._p)
    return 1


def _edit_delete_table(doc, args: dict) -> int:
    _, table = _find_table(doc, args.get("table"))
    table._tbl.getparent().remove(table._tbl)
    return 1


EDIT_HANDLERS = {
    "replace": _edit_replace,
    "insert_paragraph": _edit_insert_paragraph,
    "delete_paragraph": _edit_delete_paragraph,
    "delete_table": _edit_delete_table,
}


def word_edit(args: dict) -> dict:
    target = common.resolve_target(args)
    path, output, backup = target.path, target.output, target.backup
    operation = common.require_str(args, "operation")
    if operation not in EDIT_HANDLERS:
        raise common.ToolError("不支持的 operation：" + operation)

    doc = _open(path)
    changed = EDIT_HANDLERS[operation](doc, args)
    common.atomic_save(output, backup, lambda temp: doc.save(str(temp)))
    return {
        "path": str(path),
        "output": str(output),
        "operation": operation,
        "changed": changed,
    }
