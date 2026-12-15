# @Author: Himmeltala
# @Date: 2026-12-15 12:56:47
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment_tool\registry.py
# @Description: 按文件扩展名分发语言处理器的注册表。

"""按扩展名分发的语言处理器注册表。"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

if TYPE_CHECKING:
    from .languages.base import LanguageHandler


class LanguageRegistry:
    """扩展名到语言处理器的映射，新增语言只注册处理器。"""

    def __init__(self):
        self._by_extension: Dict[str, LanguageHandler] = {}
        self._handlers: List[LanguageHandler] = []

    def register(self, handler: LanguageHandler) -> None:
        if not handler.extensions:
            raise ValueError(f'处理器 {handler.name} 未声明扩展名')
        for extension in handler.extensions:
            normalized = extension.lower().lstrip('.')
            if not normalized:
                raise ValueError(f'处理器 {handler.name} 包含空扩展名')
            if normalized in self._by_extension:
                existing = self._by_extension[normalized]
                raise ValueError(f'扩展名 {normalized} 重复注册：{existing.name} 与 {handler.name}')
            self._by_extension[normalized] = handler
        self._handlers.append(handler)

    def handler_for(self, path: Path) -> Optional[LanguageHandler]:
        extension = path.suffix.lower().lstrip('.')
        if not extension:
            return None
        return self._by_extension.get(extension)

    @property
    def handlers(self) -> Tuple[LanguageHandler, ...]:
        return tuple(self._handlers)
