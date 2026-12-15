#!/usr/bin/env python3
# @Author: Himmeltala
# @Date: 2026-12-07 21:40:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment.py
# @Description: 给源码文件补齐或更新六字段文件头注释，支持目录批量与 dry-run。
"""命令行入口，具体实现位于 header_comment_tool 包。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from header_comment_tool.cli import run  # noqa: E402  # pyright: ignore[reportMissingImports]

if __name__ == '__main__':
    sys.exit(run())
