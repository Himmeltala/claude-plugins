from __future__ import annotations
import common
from word.blocks import _build_document


def word_create(args: dict) -> dict:
    blocks = common.require_list(args, "blocks")
    return _build_document(args, blocks)
