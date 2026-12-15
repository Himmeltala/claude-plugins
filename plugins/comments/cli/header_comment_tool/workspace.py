# @Author: Himmeltala
# @Date: 2026-12-15 12:56:45
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment_tool\workspace.py
# @Description: 文件遍历、git 根目录、作者时间等仓库元数据工具。

"""文件发现与 git 元数据读取。"""

import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator, Optional


SKIP_DIRS = {
    '.git', '.svn', 'node_modules', 'dist', 'build', 'target', 'out',
    'vendor', '.venv', 'venv', '__pycache__', '.idea', '.gradle', '.next',
}


def run(cmd, cwd=None):
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                              check=False).stdout.strip()
    except OSError:
        return ''


def git_root(start) -> Optional[Path]:
    out = run(['git', '-C', str(start), 'rev-parse', '--show-toplevel'])
    return Path(out) if out else None


def rel_path(path: Path, root: Optional[Path]) -> str:
    if root is not None:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            pass
    return path.name if root is not None else path.as_posix()


def creation_time(path: Path, root: Optional[Path], rel: str) -> str:
    if root is not None:
        out = run(['git', '-C', str(root), 'log', '--diff-filter=A', '--follow',
                   '--format=%ai', '--', rel])
        if out:
            return out.splitlines()[-1][:19]
    return datetime.fromtimestamp(path.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')


def iter_files(targets: Iterable[str]) -> Iterator[Path]:
    for target in targets:
        path = Path(target).resolve()
        if path.is_file():
            yield path
        elif path.is_dir():
            for dirpath, dirnames, filenames in os.walk(path):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                for name in sorted(filenames):
                    yield Path(dirpath) / name
