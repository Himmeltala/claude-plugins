# @Author: Himmeltala
# @Date: 2026-12-15 12:56:58
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment_tool\cli.py
# @Description: 命令行参数解析、JSON 输入输出与退出码映射。

"""命令行接口层：参数解析、输入输出与退出码。"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import ApplyOptions, ParamError
from .service import ApplyService


SCHEMA = {
    'type': 'object',
    'properties': {
        'paths': {'type': 'array', 'items': {'type': 'string'}, 'description': '文件或目录'},
        'author': {'type': 'string', 'description': '缺省取仓库 git config user.name'},
        'desc': {'type': 'string', 'description': '单个文件的 Description；Java 文件作为类说明'},
        'descMap': {'type': 'string', 'description': 'JSON 文件：相对仓库根的路径 -> Description；Java 可用 路径#类名'},
        'dateMap': {'type': 'string', 'description': 'JSON 文件：相对仓库根的路径 -> Date'},
        'dryRun': {'type': 'boolean', 'description': '只输出将做的改动，不写文件'},
        'now': {'type': 'string', 'description': '覆盖 LastEditTime，格式 YYYY-MM-DD HH:MM:SS'},
    },
    'required': ['paths'],
}

COMMANDS = {
    'apply': {'description': '补齐或更新六字段文件头注释；Java 文件补充类 Javadoc', 'schema': SCHEMA},
}


def print_json(data: Any, pretty: bool = False) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2 if pretty else None))


def load_arguments(args) -> Dict[str, Any]:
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


def read_map(value: Optional[str]) -> Dict[str, str]:
    if not value:
        return {}
    try:
        data = json.loads(Path(value).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise ParamError(f'映射文件读取失败：{value}：{exc}') from exc
    if not isinstance(data, dict):
        raise ParamError(f'映射文件必须是 JSON 对象：{value}')
    return data


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog='header_comment.py',
        description='文件头注释工具：apply；参数用 --json 或 --args-file，缺省读 stdin',
    )
    parser.add_argument('command', nargs='?', help='命令名，或 list / schema；省略时打印用法')
    parser.add_argument('item', nargs='?', help='schema 后的命令名')
    parser.add_argument('--json', help='参数 JSON 字符串；缺省从 stdin 读')
    parser.add_argument('--args-file', help='从文件读参数 JSON')
    parser.add_argument('--pretty', action='store_true', help='格式化输出 JSON')
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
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
    options = ApplyOptions(
        paths=tuple(str(path) for path in paths),
        author=params.get('author') or '',
        desc=params.get('desc') or '',
        desc_map=read_map(params.get('descMap')),
        date_map=read_map(params.get('dateMap')),
        dry_run=bool(params.get('dryRun')),
        now=params.get('now') or datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    )
    result = ApplyService().apply(options)
    print_json(result, args.pretty)
    return 0


def run(argv: Optional[List[str]] = None) -> int:
    try:
        return main(argv)
    except ParamError as exc:
        print(exc, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(str(exc) or '执行失败', file=sys.stderr)
        return 1
