# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\cli\word\__init__.py
# @Description: Word 工具与注册表导出。

from __future__ import annotations

from word.registry import TOOLS
from word.inspect import word_inspect
from word.create import word_create
from word.markdown import word_markdown
from word.template import word_fill_table
from word.template import word_fill_placeholders
from word.edit import word_edit
from word.insert_image import word_insert_image
from word.extract import word_extract_markdown
