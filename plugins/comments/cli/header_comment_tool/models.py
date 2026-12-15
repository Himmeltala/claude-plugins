# @Author: Himmeltala
# @Date: 2026-12-15 12:56:44
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment_tool\models.py
# @Description: 命令行与处理器之间共享的数据契约和参数错误定义。

"""跨层共享的数据契约与参数错误。"""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Optional, Tuple


STATUS_ADD = 'add'
STATUS_UPDATE = 'update'
STATUS_FILL = 'fill'
STATUS_OK = 'ok'
STATUS_SKIP = 'skip'
WRITE_STATUSES = {STATUS_ADD, STATUS_UPDATE, STATUS_FILL}


class ParamError(Exception):
    """参数或用法错误，退出码 2。"""


@dataclass(frozen=True)
class ApplyOptions:
    paths: Tuple[str, ...]
    author: str
    desc: str
    desc_map: Mapping[str, str]
    date_map: Mapping[str, str]
    dry_run: bool
    now: str


@dataclass(frozen=True)
class ProcessRequest:
    path: Path
    text: str
    rel: str
    root: Optional[Path]
    author: str
    now: str
    desc: str
    desc_map: Mapping[str, str]
    date_override: Optional[str]
    creation_time: Callable[[], str]


@dataclass(frozen=True)
class ProcessResult:
    status: str
    detail: str
    updated_text: Optional[str] = None
