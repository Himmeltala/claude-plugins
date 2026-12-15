# @Author: Himmeltala
# @Date: 2026-12-15 12:56:47
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment_tool\languages\base.py
# @Description: 语言处理器抽象契约与能力声明。

"""语言处理器契约。"""

from abc import ABC, abstractmethod
from typing import Tuple

from ..models import ProcessRequest, ProcessResult


class LanguageHandler(ABC):
    """单一语言或注释方言的处理策略。"""

    name: str = ''
    extensions: Tuple[str, ...] = ()
    requires_author: bool = True

    @abstractmethod
    def process(self, request: ProcessRequest) -> ProcessResult:
        """根据文件内容返回处理结果与新文本，不直接读写磁盘。"""
