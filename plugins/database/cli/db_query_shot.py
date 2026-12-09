#!/usr/bin/env python3

# @Author: Himmeltala
# @Date: 2026-12-07 16:05:31
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-09 23:47:49
# @FilePath: \plugins\database\cli\db_query_shot.py
# @Description: 数据库查询结果截图页生成器，按 JSON 规格输出 Navicat 风格 HTML。

"""数据库查询结果截图页生成器。

用法:
  python3 db_query_shot.py render --json '{"tab": "...", "columns": [...], "rows": [...], "out": "/path/query.html"}'
  python3 db_query_shot.py list
  python3 db_query_shot.py schema render

参数:
  tab      顶部标签，如 "tb_ammo_history @scwlw20261201 (11.1.101.80:7012)"
  columns  字段名数组
  rows     行数组
  mark     需要红框的行下标，可选；截图时用 selector #mark
  theme    dark 或 light，默认 dark
  out      HTML 输出路径
"""

import argparse
import json
import sys
from pathlib import Path

CSS = '''
  html {
    color-scheme: dark;
    --page-bg: #1e1f22;
    --tabbar-bg: #2b2d31;
    --tabbar-border: #3c4048;
    --tab-bg: #26282c;
    --tab-border: #3c4048;
    --tab-color: #d4d4d8;
    --wrap-bg: #26282c;
    --th-bg: #2f3136;
    --th-border: #464a54;
    --th-color: #e4e4e7;
    --td-border: #35373c;
    --row-even: #2a2c31;
    --text: #d4d4d8;
  }
  html[data-theme="light"] {
    color-scheme: light;
    --page-bg: #eceff3;
    --tabbar-bg: #e3e7ec;
    --tabbar-border: #b9c2cc;
    --tab-bg: #fff;
    --tab-border: #b9c2cc;
    --tab-color: #333;
    --wrap-bg: #fff;
    --th-bg: #f4f6f8;
    --th-border: #ccd4dd;
    --th-color: #333;
    --td-border: #e3e8ee;
    --row-even: #fbfcfe;
    --text: #222;
  }
  body { font-family: "Noto Sans CJK SC", "Noto Sans CJK TC", sans-serif; margin: 0; background: var(--page-bg); color: var(--text); }
  .tabbar { background: var(--tabbar-bg); border-bottom: 1px solid var(--tabbar-border); padding: 4px 0 0 8px; font-size: 12px; }
  .tab { display: inline-block; background: var(--tab-bg); border: 1px solid var(--tab-border); border-bottom: none; padding: 4px 12px; margin-right: 2px; color: var(--tab-color); }
  .wrap { padding: 10px; background: var(--wrap-bg); }
  table { border-collapse: collapse; font-size: 13px; background: var(--wrap-bg); }
  th { background: var(--th-bg); border: 1px solid var(--th-border); font-weight: normal; color: var(--th-color); padding: 4px 12px; text-align: left; }
  td { border: 1px solid var(--td-border); padding: 3px 12px; white-space: nowrap; }
  tr:nth-child(even) td { background: var(--row-even); }
'''

SCHEMA = {
    'type': 'object',
    'properties': {
        'tab': {'type': 'string', 'description': '顶部标签：表名 @库名 (主机:端口)'},
        'columns': {'type': 'array', 'items': {'type': 'string'}, 'description': '字段名'},
        'rows': {'type': 'array', 'description': '结果行'},
        'mark': {'type': 'number', 'description': '需要红框的行下标；截图时用 selector #mark'},
        'theme': {'type': 'string', 'enum': ['dark', 'light'], 'description': '默认 dark'},
        'out': {'type': 'string', 'description': 'HTML 输出路径'},
    },
    'required': ['tab', 'columns', 'rows', 'out'],
}

COMMANDS = {
    'render': {'description': '按 JSON 规格生成查询结果 HTML', 'schema': SCHEMA},
}


class ParamError(Exception):
    """参数或用法错误，退出码 2。"""


def render(spec):
    head = "".join(f"<th>{c}</th>" for c in spec["columns"])
    rows = []
    mark = spec.get("mark")
    for i, row in enumerate(spec["rows"]):
        rid = ' id="mark"' if mark == i else ""
        cells = "".join(f"<td>{v}</td>" for v in row)
        rows.append(f"<tr{rid}>{cells}</tr>")
    theme = spec.get("theme", "dark")
    if theme not in ("dark", "light"):
        theme = "dark"
    return f'''<!DOCTYPE html>
<html lang="zh-CN" data-theme="{theme}"><head><meta charset="UTF-8"><style>{CSS}</style></head>
<body>
  <div class="tabbar"><span class="tab">{spec["tab"]}</span></div>
  <div class="wrap"><table><tr>{head}</tr>{''.join(rows)}</table></div>
</body></html>'''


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


def main() -> int:
    ap = argparse.ArgumentParser(
        prog='db_query_shot.py',
        description='查询结果截图页生成器：render；参数用 --json 或 --args-file，缺省读 stdin',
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
    if args.command != 'render':
        raise ParamError(f'未知命令：{args.command}')

    spec = load_arguments(args)
    for key in SCHEMA['required']:
        if spec.get(key) is None:
            raise ParamError(f'缺少参数 {key}')
    out = Path(spec['out']).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(spec), encoding='utf-8')
    print_json({'ok': True, 'out': str(out)}, args.pretty)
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
        print(str(exc) or '生成失败', file=sys.stderr)
        sys.exit(1)
