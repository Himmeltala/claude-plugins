from __future__ import annotations
import re
import common
from word.constants import EDIT_SCOPES, INSERT_POSITIONS
from word.shared import _open, _find_table, _iter_table_paragraphs, _iter_all_paragraphs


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
    runs = paragraph.runs
    if not runs:
        return 0
    texts = [run.text for run in runs]
    full = "".join(texts)
    matches = list(regex.finditer(full))
    if not matches:
        return 0
    if any(match.start() == match.end() for match in matches):
        raise common.ToolError("find 不能匹配空字符串，请改写正则")

    new_texts = list(texts)
    offsets = []
    position = 0
    for text in texts:
        offsets.append((position, position + len(text)))
        position += len(text)

    for match in reversed(matches):
        start, end = match.start(), match.end()
        first = next(i for i, (_, right) in enumerate(offsets) if right > start)
        for index, (left, right) in enumerate(offsets):
            if right <= start or left >= end:
                continue
            local_start = max(start, left) - left
            local_end = min(end, right) - left
            if index == first:
                new_texts[index] = (
                    new_texts[index][:local_start]
                    + replacement
                    + new_texts[index][local_end:]
                )
            else:
                new_texts[index] = new_texts[index][:local_start] + new_texts[index][local_end:]

    for run, text in zip(runs, new_texts):
        if run.text != text:
            run.text = text
    return len(matches)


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
            if paragraph.text == selector:
                return paragraph
        raise common.ToolError(f"找不到文本完全匹配的段落：{selector}")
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


def _edit_insert_paragraph(doc, args: dict) -> int:
    selector = args.get("selector")
    text = common.require_str(args, "text")
    position = common.opt_str(args, "position", "after")
    if position not in INSERT_POSITIONS:
        raise common.ToolError("position 只能是 before 或 after")
    style = common.opt_str(args, "style")
    if style is not None and style not in [item.name for item in doc.styles]:
        raise common.ToolError(f"样式不存在：{style}")
    paragraph = _find_body_paragraph(doc, selector)
    created = paragraph.insert_paragraph_before(text, style=style)
    if position == "after":
        paragraph._p.addnext(created._p)
    return 1


def _edit_delete_paragraph(doc, args: dict) -> int:
    paragraph = _find_body_paragraph(doc, args.get("selector"))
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
        "warnings": [],
    }
