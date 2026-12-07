#!/usr/bin/env python3
# @Author: Himmeltala
# @Date: 2026-12-07 21:40:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:53:51
# @FilePath: \plugins\comment-conventions\cli\header_comment.py
# @Description: 给源码文件补齐或更新六字段文件头注释，支持目录批量与 dry-run。
"""六字段文件头注释工具。

用法:
  python3 header_comment.py <文件或目录>... [选项]

选项:
  --author NAME     作者；缺省取仓库 git config user.name
  --desc-map FILE   JSON，键为相对仓库根的路径，值为 Description
  --desc TEXT       单个文件的 Description（只配一个文件时使用）
  --dry-run         只打印将要做的改动，不写文件
  --now TIME        覆盖 LastEditTime，格式 YYYY-MM-DD HH:MM:SS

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


def main():
    ap = argparse.ArgumentParser(description='补齐或更新六字段文件头注释')
    ap.add_argument('paths', nargs='+', help='文件或目录')
    ap.add_argument('--author')
    ap.add_argument('--desc-map')
    ap.add_argument('--desc', default='')
    ap.add_argument('--date-map', help='JSON，键为相对仓库根的路径，值为 Date')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--now')
    args = ap.parse_args()

    now = args.now or datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    desc_map = {}
    if args.desc_map:
        desc_map = json.loads(Path(args.desc_map).read_text(encoding='utf-8'))
    date_map = {}
    if args.date_map:
        date_map = json.loads(Path(args.date_map).read_text(encoding='utf-8'))

    targets = list(iter_files(args.paths))
    files = []
    for p in targets:
        kind = DIALECTS.get(p.suffix.lower().lstrip('.'))
        if kind and p.is_file():
            files.append((p, kind))
    if not files:
        print('没有找到可处理源码文件')
        return 0

    by_root = {}
    for p, kind in files:
        root = git_root(p.parent)
        by_root.setdefault(root, []).append((p, kind))

    reports = []
    for root, items in by_root.items():
        author = args.author or (run(['git', '-C', str(root), 'config', 'user.name'])
                                 if root else '')
        if not author:
            print('缺少作者：传 --author，或在 git 仓库内配置 user.name', file=sys.stderr)
            return 2
        if args.desc and len(items) > 1:
            print('--desc 只能用于单个文件，多个文件请用 --desc-map', file=sys.stderr)
            return 2
        for p, kind in items:
            rel = rel_path(p, root) if root else p.as_posix()
            desc = desc_map.get(rel) or desc_map.get(rel.replace('\\', '/')) or args.desc
            date_override = date_map.get(rel) or date_map.get(rel.replace('\\', '/'))
            reports.append(process(p, kind, author, now, desc, root, args.dry_run, date_override))

    for line in reports:
        print(line)
    return 0


if __name__ == '__main__':
    sys.exit(main())
