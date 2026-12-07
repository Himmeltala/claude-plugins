# @Author: Himmeltala
# @Date: 2026-12-02 15:23:42
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\word\insert_image.py
# @Description: 向已有文档追加图片与图注。

from __future__ import annotations

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

import common
from word.edit import _find_body_paragraph
from word.shared import _open


def _new_image_paragraph(doc, args: dict):
    position = common.opt_str(args, "position", "end")
    if position == "end":
        return doc.add_paragraph()
    if position != "after":
        raise common.ToolError("position 只能是 end 或 after")
    selector = args.get("selector")
    if selector is None:
        raise common.ToolError("position=after 时必须传 selector（段落序号或完整文本）")
    anchor = _find_body_paragraph(doc, selector)
    paragraph = anchor.insert_paragraph_before()
    anchor._p.addnext(paragraph._p)
    return paragraph


def word_insert_image(args: dict) -> dict:
    target = common.resolve_target(args)
    image_path = common.expand_path(common.require_str(args, "image"))
    if not image_path.is_file():
        raise common.ToolError(f"图片不存在：{image_path}")

    try:
        width_cm = float(args.get("width_cm", 14.5))
    except (TypeError, ValueError) as exc:
        raise common.ToolError("width_cm 必须是数字") from exc
    if width_cm <= 0:
        raise common.ToolError("width_cm 必须大于 0")

    caption = common.opt_str(args, "caption")
    doc = _open(target.path)
    paragraph = _new_image_paragraph(doc, args)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.add_run().add_picture(str(image_path), width=Cm(width_cm))

    if caption:
        caption_paragraph = doc.add_paragraph()
        paragraph._p.addnext(caption_paragraph._p)
        caption_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = caption_paragraph.add_run(caption)
        run.font.size = Pt(9)

    common.atomic_save(target.output, target.backup, lambda temp: doc.save(str(temp)))
    return {
        "path": str(target.path),
        "output": str(target.output),
        "image": str(image_path),
        "caption": caption or "",
        "width_cm": width_cm,
    }
