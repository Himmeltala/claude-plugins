# @Author: Himmeltala
# @Date: 2026-11-30 11:00:33
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\cli\common.py
# @Description: 参数校验、文件目标与原子保存等公共工具。

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path


class ToolError(Exception):
    pass


@dataclass(frozen=True)
class FileTarget:
    path: Path
    output: Path
    backup: bool


def expand_path(value: str) -> Path:
    return Path(value).expanduser()


def resolve_target(args: dict, backup_default: bool = True) -> FileTarget:
    path = expand_path(require_str(args, "path"))
    output_value = opt_str(args, "output")
    output = expand_path(output_value) if output_value else path
    backup = opt_bool(args, "backup", backup_default)
    return FileTarget(path=path, output=output, backup=backup)


def require_str(args: dict, key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value:
        raise ToolError(f"缺少参数 {key}，或不是非空字符串")
    return value


def opt_str(args: dict, key: str, default=None):
    value = args.get(key, default)
    if value is not None and not isinstance(value, str):
        raise ToolError(f"参数 {key} 必须是字符串")
    return value


def opt_int(args: dict, key: str, default: int) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(f"参数 {key} 必须是整数")
    return value


def opt_bool(args: dict, key: str, default: bool) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise ToolError(f"参数 {key} 必须是布尔值")
    return value


def require_list(args: dict, key: str) -> list:
    value = args.get(key)
    if not isinstance(value, list) or not value:
        raise ToolError(f"缺少参数 {key}，或不是非空数组")
    return value


def atomic_save(path: Path, backup: bool, writer) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        shutil.copy2(path, Path(str(path) + ".bak"))
    temp = path.parent / f".{path.stem}.tmp{os.getpid()}{path.suffix}"
    try:
        writer(temp)
        os.replace(temp, path)
    except Exception:
        if temp.exists():
            temp.unlink()
        raise
    return path
