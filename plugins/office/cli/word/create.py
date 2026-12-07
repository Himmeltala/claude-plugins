# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\cli\word\create.py
# @Description: 新建 docx：按内容块生成整篇文档。

from __future__ import annotations
import common
from word.blocks import _build_document


def word_create(args: dict) -> dict:
    blocks = common.require_list(args, "blocks")
    return _build_document(args, blocks)
