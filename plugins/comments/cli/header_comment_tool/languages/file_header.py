# @Author: Himmeltala
# @Date: 2026-12-15 12:56:50
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment_tool\languages\file_header.py
# @Description: 通用六字段文件头处理器，按注释方言注册各语言扩展名。

"""通用六字段文件头处理器，按语言注释方言参数化。"""

import re
from typing import Dict, List, Optional, Tuple

from ..models import (
    ProcessRequest,
    ProcessResult,
    STATUS_ADD,
    STATUS_FILL,
    STATUS_OK,
    STATUS_UPDATE,
)
from .base import LanguageHandler


FIELDS = ['Author', 'Date', 'LastEditors', 'LastEditTime', 'FilePath', 'Description']
FIELD_RE = re.compile(
    r'@(Author|Date|LastEditors|LastEditTime|FilePath|Description):\s*(.*)')

DIALECT_EXTENSIONS: Dict[str, Tuple[str, ...]] = {
    'block': (
        'js', 'ts', 'jsx', 'tsx', 'mjs', 'cjs',
        'css', 'scss', 'sass', 'less',
        'kt', 'kts', 'cs', 'scala', 'groovy', 'rs', 'dart', 'swift',
    ),
    'html': ('html', 'htm', 'vue', 'xml', 'svg'),
    'hash': ('py', 'sh', 'bash', 'zsh', 'yml', 'yaml', 'toml', 'rb', 'pl'),
    'slash': ('go',),
    'dash': ('sql',),
}


def in_comment(line: str, dialect: str) -> bool:
    """@FilePath 所在行必须真是注释行，避免把文档字符串里的字样当成头。"""
    stripped = line.strip()
    if dialect == 'block':
        return stripped.startswith(('*', '/*', '*/'))
    if dialect == 'html':
        return stripped.startswith(('*', '<!--', '-->'))
    prefix = '#' if dialect == 'hash' else ('//' if dialect == 'slash' else '--')
    return stripped.startswith(prefix)


def header_fields(lines: List[str], dialect: str) -> Optional[Tuple[int, int, Dict[str, str]]]:
    """返回 (start, end, fields)；end 为尾后下标，没有头返回 None。"""
    limit = min(len(lines), 160)
    idx = next((i for i in range(limit)
                if '@FilePath:' in lines[i] and in_comment(lines[i], dialect)), None)
    if idx is None:
        return None
    if dialect == 'block':
        start = idx
        while start >= 0 and not lines[start].lstrip().startswith('/*'):
            start -= 1
        if start < 0:
            return None
        end = idx
        while end < len(lines) and '*/' not in lines[end]:
            end += 1
        end += 1
    elif dialect == 'html':
        start = idx
        while start >= 0 and '<!--' not in lines[start]:
            start -= 1
        if start < 0:
            return None
        end = idx
        while end < len(lines) and '-->' not in lines[end]:
            end += 1
        end += 1
    else:
        prefix = '#' if dialect == 'hash' else ('//' if dialect == 'slash' else '--')
        start = idx
        while start - 1 >= 0 and lines[start - 1].strip().startswith(prefix):
            start -= 1
        end = idx + 1
        while end < len(lines) and lines[end].strip().startswith(prefix):
            end += 1
    fields = {}
    for line in lines[start:end]:
        match = FIELD_RE.search(line)
        if match:
            fields[match.group(1)] = match.group(2).strip()
    return start, end, fields


def format_block(dialect: str, values: Dict[str, str]) -> str:
    order = [f'@{field}: {values.get(field, "")}' for field in FIELDS]
    if dialect == 'html':
        return '<!--\n' + '\n'.join(' * ' + item for item in order) + '\n-->\n'
    if dialect == 'block':
        return '/*\n' + '\n'.join(' * ' + item for item in order) + '\n */\n'
    prefix = '#' if dialect == 'hash' else ('//' if dialect == 'slash' else '--')
    return '\n'.join(f'{prefix} {item}' for item in order) + '\n'


def insert_index(lines: List[str], dialect: str) -> int:
    if dialect in ('hash', 'slash') and lines and lines[0].startswith('#!'):
        return 1
    return 0


class FileHeaderHandler(LanguageHandler):
    """六字段文件头处理器，同一种方言的扩展名共用一个实例。"""

    requires_author = True

    def __init__(self, dialect: str, extensions: Tuple[str, ...]):
        self.name = f'file-header-{dialect}'
        self.dialect = dialect
        self.extensions = tuple(ext.lstrip('.').lower() for ext in extensions)

    def process(self, request: ProcessRequest) -> ProcessResult:
        lines = request.text.splitlines(keepends=True)
        file_path_value = '\\' + request.rel.replace('\\', '/').replace('/', '\\')
        found = header_fields(lines, self.dialect)

        if found:
            start, end, fields = found
            if all(field in fields for field in FIELDS):
                changed = 0
                for index in range(start, end):
                    match = FIELD_RE.search(lines[index])
                    if not match:
                        continue
                    field_name = match.group(1)
                    if field_name == 'LastEditors' and match.group(2) != request.author:
                        lines[index] = FIELD_RE.sub(f'@{field_name}: {request.author}', lines[index])
                        changed += 1
                    elif field_name == 'LastEditTime' and match.group(2) != request.now:
                        lines[index] = FIELD_RE.sub(f'@{field_name}: {request.now}', lines[index])
                        changed += 1
                if not changed:
                    return ProcessResult(STATUS_OK, '已是最新')
                return ProcessResult(STATUS_UPDATE, 'LastEditors/LastEditTime', ''.join(lines))

            values = dict(fields)
            values.setdefault('Author', request.author)
            values.setdefault('Date', request.date_override or request.creation_time())
            values.setdefault('LastEditors', request.author)
            values.setdefault('LastEditTime', request.now)
            values.setdefault('FilePath', file_path_value)
            values.setdefault('Description', request.desc)
            values['LastEditors'] = request.author
            values['LastEditTime'] = request.now
            lines[start:end] = [format_block(self.dialect, values)]
            return ProcessResult(STATUS_FILL, '补全到六字段', ''.join(lines))

        values = {
            'Author': request.author,
            'Date': request.date_override or request.creation_time(),
            'LastEditors': request.author,
            'LastEditTime': request.now,
            'FilePath': file_path_value,
            'Description': request.desc,
        }
        at = insert_index(lines, self.dialect)
        block = format_block(self.dialect, values)
        prefix = '\n' if at == 1 and self.dialect in ('hash', 'slash') else ''
        lines[at:at] = (prefix + block + '\n').splitlines(keepends=True)
        return ProcessResult(STATUS_ADD, '新增文件头', ''.join(lines))


def register(registry) -> None:
    for dialect, extensions in DIALECT_EXTENSIONS.items():
        registry.register(FileHeaderHandler(dialect, extensions))
