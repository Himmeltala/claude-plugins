# @Author: Himmeltala
# @Date: 2026-12-15 12:56:48
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment_tool\languages\__init__.py
# @Description: 自动发现并加载 languages 目录下的语言处理器。

"""语言处理器自动发现入口。"""

import importlib
import pkgutil

from ..registry import LanguageRegistry


def build_registry() -> LanguageRegistry:
    registry = LanguageRegistry()
    modules = sorted(pkgutil.iter_modules(__path__), key=lambda item: item.name)
    for module_info in modules:
        if module_info.name.startswith('_') or module_info.name == 'base':
            continue
        module = importlib.import_module(f'{__name__}.{module_info.name}')
        register = getattr(module, 'register', None)
        if callable(register):
            register(registry)
    return registry
