#!/usr/bin/env python3
# @Author: Himmeltala
# @Date: 2026-12-07 21:40:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-09 23:47:49
# @FilePath: \plugins\comment-conventions\cli\header_comment.py
# @Description: 给源码文件补齐或更新六字段文件头注释，支持目录批量与 dry-run。
"""六字段文件头注释工具。

用法:
  python3 header_comment.py apply --json '{"paths": ["src"], "dryRun": true}'
  python3 header_comment.py list
  python3 header_comment.py schema apply

参数:
  paths    文件或目录数组，必填
  author   作者；缺省取仓库 git config user.name
  desc     单个文件的 Description（只配一个文件时使用）
  descMap  JSON 文件，键为相对仓库根的路径，值为 Description
  dateMap  JSON 文件，键为相对仓库根的路径，值为 Date
  dryRun   只输出将做的改动，不写文件
  now      覆盖 LastEditTime，格式 YYYY-MM-DD HH:MM:SS

规则与 SKILL.md 一致：已有完整六字段只更新 LastEditors、LastEditTime；
缺字段按原值补全；没有头则整块插入。
"""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path


class ParamError(Exception):
    """参数或用法错误，退出码 2。"""


SKIP_DIRS = {
    '.git', '.svn', 'node_modules', 'dist', 'build', 'target', 'out',
    'vendor', '.venv', 'venv', '__pycache__', '.idea', '.gradle', '.next',
}

# 扩展名 -> 方言；Java 不写文件头，不在表内
DIALECTS = {
    'js': 'block', 'ts': 'block', 'jsx': 'block', 'tsx': 'block',
    'mjs': 'block', 'cjs': 'block',
    'css': 'block', 'scss': 'block', 'sass': 'block', 'less': 'block',
    'kt': 'block', 'kts': 'block', 'cs': 'block', 'scala': 'block',
    'groovy': 'block', 'rs': 'block', 'dart': 'block', 'swift': 'block',
    'html': 'html', 'htm': 'html', 'vue': 'html', 'xml': 'html', 'svg': 'html',
    'py': 'hash', 'sh': 'hash', 'bash': 'hash', 'zsh': 'hash',
    'yml': 'hash', 'yaml': 'hash', 'toml': 'hash', 'rb': 'hash', 'pl': 'hash',
    'go': 'slash', 'sql': 'dash',
}

FIELDS = ['Author', 'Date', 'LastEditors', 'LastEditTime', 'FilePath', 'Description']
FIELD_RE = re.compile(r'@(Author|Date|LastEditors|LastEditTime|FilePath|Description):\s*(.*)')


def run(cmd, cwd=None):
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                              check=False).stdout.strip()
    except OSError:
        return ''


def git_root(start):
    out = run(['git', '-C', str(start), 'rev-parse', '--show-toplevel'])
    return Path(out) if out else None


def rel_path(path, root):
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


def creation_time(path, root, rel):
    if root is not None:
        out = run(['git', '-C', str(root), 'log', '--diff-filter=A', '--follow',
                   '--format=%ai', '--', rel])
        if out:
            return out.splitlines()[-1][:19]
    return datetime.fromtimestamp(path.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')


def in_comment(line, kind):
    """@FilePath 所在行必须真是注释行，避免把文档字符串里的字样当成头。"""
    s = line.strip()
    if kind == 'block':
        return s.startswith(('*', '/*', '*/'))
    if kind == 'html':
        return s.startswith(('*', '<!--', '-->'))
    prefix = '#' if kind == 'hash' else ('//' if kind == 'slash' else '--')
    return s.startswith(prefix)


def header_fields(lines, kind):
    """返回 (start, end, fields)；end 为尾后下标，没有头返回 None。"""
    limit = min(len(lines), 160)
    idx = next((i for i in range(limit)
                if '@FilePath:' in lines[i] and in_comment(lines[i], kind)), None)
    if idx is None:
        return None
    if kind == 'block':
        start = idx
        while start >= 0 and not lines[start].lstrip().startswith('/*'):
            start -= 1
        if start < 0:
            return None
        end = idx
        while end < len(lines) and '*/' not in lines[end]:
            end += 1
        end += 1
    elif kind == 'html':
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
        prefix = '#' if kind == 'hash' else ('//' if kind == 'slash' else '--')
        start = idx
        while start - 1 >= 0 and lines[start - 1].strip().startswith(prefix):
            start -= 1
        end = idx + 1
        while end < len(lines) and lines[end].strip().startswith(prefix):
            end += 1
    fields = {}
    for line in lines[start:end]:
        m = FIELD_RE.search(line)
        if m:
            fields[m.group(1)] = m.group(2).strip()
    return start, end, fields


def format_block(kind, values):
    order = [f'@{f}: {values.get(f, "")}' for f in FIELDS]
    if kind == 'html':
        return '<!--\n' + '\n'.join(' * ' + x for x in order) + '\n-->\n'
    if kind == 'block':
        return '/*\n' + '\n'.join(' * ' + x for x in order) + '\n */\n'
    prefix = '#' if kind == 'hash' else ('//' if kind == 'slash' else '--')
    return '\n'.join(f'{prefix} {x}' for x in order) + '\n'


def insert_index(lines, kind):
    if kind in ('py', 'hash', 'slash') and lines and lines[0].startswith('#!'):
        return 1
    return 0


def process(path, kind, author, now, desc, root, dry_run, date_override=None):
    try:
        text = path.read_text(encoding='utf-8')
    except (UnicodeDecodeError, OSError) as exc:
        return f'skip   {path}: 非 UTF-8 文本或不可读（{exc.__class__.__name__}）'
    lines = text.splitlines(keepends=True)
    rel = rel_path(path, root) if root else path.as_posix()
    fp = '\\' + rel.replace('\\', '/').replace('/', '\\')
    found = header_fields(lines, kind)

    if found:
        start, end, fields = found
        if all(f in fields for f in FIELDS):
            changed = 0
            for i in range(start, end):
                m = FIELD_RE.search(lines[i])
                if not m:
                    continue
                name = m.group(1)
                if name == 'LastEditors' and m.group(2) != author:
                    lines[i] = FIELD_RE.sub(f'@{name}: {author}', lines[i])
                    changed += 1
                elif name == 'LastEditTime' and m.group(2) != now:
                    lines[i] = FIELD_RE.sub(f'@{name}: {now}', lines[i])
                    changed += 1
            if not changed:
                return f'ok     {rel}: 已是最新'
            action = f'update {rel}: LastEditors/LastEditTime'
        else:
            values = dict(fields)
            values.setdefault('Author', author)
            values.setdefault('Date', date_override or creation_time(path, root, rel))
            values.setdefault('LastEditors', author)
            values.setdefault('LastEditTime', now)
            values.setdefault('FilePath', fp)
            values.setdefault('Description', desc)
            values['LastEditors'] = author
            values['LastEditTime'] = now
            lines[start:end] = [format_block(kind, values)]
            action = f'fill   {rel}: 补全到六字段'
    else:
        values = {
            'Author': author,
            'Date': date_override or creation_time(path, root, rel),
            'LastEditors': author,
            'LastEditTime': now,
            'FilePath': fp,
            'Description': desc,
        }
        at = insert_index(lines, kind)
        block = format_block(kind, values)
        prefix = '\n' if at == 1 and kind in ('py', 'hash', 'slash') else ''
        lines[at:at] = (prefix + block + '\n').splitlines(keepends=True)
        action = f'add    {rel}: 新增文件头'

    if dry_run:
        return '(dry)  ' + action
    path.write_text(''.join(lines), encoding='utf-8')
    return action


def iter_files(targets):
    for target in targets:
        p = Path(target).resolve()
        if p.is_file():
            yield p
        elif p.is_dir():
            for dirpath, dirnames, filenames in os.walk(p):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                for name in sorted(filenames):
                    yield Path(dirpath) / name


SCHEMA = {
    'type': 'object',
    'properties': {
        'paths': {'type': 'array', 'items': {'type': 'string'}, 'description': '文件或目录'},
        'author': {'type': 'string', 'description': '缺省取仓库 git config user.name'},
        'desc': {'type': 'string', 'description': '单个文件的 Description'},
        'descMap': {'type': 'string', 'description': 'JSON 文件：相对仓库根的路径 -> Description'},
        'dateMap': {'type': 'string', 'description': 'JSON 文件：相对仓库根的路径 -> Date'},
        'dryRun': {'type': 'boolean', 'description': '只输出将做的改动，不写文件'},
        'now': {'type': 'string', 'description': '覆盖 LastEditTime，格式 YYYY-MM-DD HH:MM:SS'},
    },
    'required': ['paths'],
}

COMMANDS = {
    'apply': {'description': '补齐或更新六字段文件头注释', 'schema': SCHEMA},
}


def print_json(data, pretty: bool = False) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2 if pretty else None))


def load_arguments(args) -> dict:
    if args.args_file:
        text = Path(args.args_file).read_text(encoding='utf-8')
    elif args.json is not None:
        text = args.json
    else:
        text = '' if sys.stdin.isatty() else sys.stdin.read()
    text = text.strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ParamError(f'参数解析失败：{exc}') from exc
    if not isinstance(value, dict):
        raise ParamError('参数必须是 JSON 对象')
    return value


def read_map(value) -> dict:
    if not value:
        return {}
    try:
        data = json.loads(Path(value).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise ParamError(f'映射文件读取失败：{value}：{exc}') from exc
    if not isinstance(data, dict):
        raise ParamError(f'映射文件必须是 JSON 对象：{value}')
    return data


def main() -> int:
    ap = argparse.ArgumentParser(
        prog='header_comment.py',
        description='文件头注释工具：apply；参数用 --json 或 --args-file，缺省读 stdin',
    )
    ap.add_argument('command', nargs='?', help='命令名，或 list / schema；省略时打印用法')
    ap.add_argument('item', nargs='?', help='schema 后的命令名')
    ap.add_argument('--json', help='参数 JSON 字符串；缺省从 stdin 读')
    ap.add_argument('--args-file', help='从文件读参数 JSON')
    ap.add_argument('--pretty', action='store_true', help='格式化输出 JSON')
    args = ap.parse_args()

    if not args.command:
        ap.print_help()
        return 0
    if args.command == 'list':
        print_json([{'name': name, 'description': item['description']}
                    for name, item in COMMANDS.items()], args.pretty)
        return 0
    if args.command == 'schema':
        item = COMMANDS.get(args.item)
        if item is None:
            raise ParamError(f'未知命令：{args.item}')
        print_json(item['schema'], True)
        return 0
    if args.command != 'apply':
        raise ParamError(f'未知命令：{args.command}')

    params = load_arguments(args)
    paths = params.get('paths')
    if not isinstance(paths, list) or not paths:
        raise ParamError('缺少参数 paths，或不是非空数组')
    now = params.get('now') or datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    dry_run = bool(params.get('dryRun'))
    desc = params.get('desc') or ''
    desc_map = read_map(params.get('descMap'))
    date_map = read_map(params.get('dateMap'))

    files = []
    for p in iter_files(paths):
        kind = DIALECTS.get(p.suffix.lower().lstrip('.'))
        if kind and p.is_file():
            files.append((p, kind))
    if not files:
        print_json({'ok': True, 'count': 0, 'actions': [],
                    'note': '没有找到可处理源码文件'}, args.pretty)
        return 0

    by_root = {}
    for p, kind in files:
        by_root.setdefault(git_root(p.parent), []).append((p, kind))

    actions = []
    for root, items in by_root.items():
        author = params.get('author') or (run(['git', '-C', str(root), 'config', 'user.name'])
                                          if root else '')
        if not author:
            raise ParamError('缺少作者：传 author，或在 git 仓库内配置 user.name')
        if desc and len(items) > 1:
            raise ParamError('desc 只能用于单个文件，多个文件请用 descMap')
        for p, kind in items:
            rel = rel_path(p, root) if root else p.as_posix()
            value = desc_map.get(rel) or desc_map.get(rel.replace('\\', '/')) or desc
            date_override = date_map.get(rel) or date_map.get(rel.replace('\\', '/'))
            actions.append(process(p, kind, author, now, value, root, dry_run, date_override))

    print_json({'ok': True, 'count': len(actions), 'actions': actions}, args.pretty)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except ParamError as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        print(str(exc) or '执行失败', file=sys.stderr)
        sys.exit(1)
