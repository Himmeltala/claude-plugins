#!/usr/bin/env python3

# @Author: Himmeltala
# @Date: 2026-12-12 19:36:47
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-12 19:36:47
# @FilePath: \plugins\remote-access\cli\command_shot.py
# @Description: 远程命令截图页生成器，按 JSON 规格输出终端面板风格 HTML。

"""远程命令截图页生成器。

用法:
  python3 command_shot.py render --json '{"command": "df -h", "stdout": "...", "out": "/path/cmd.html"}'
  python3 command_shot.py list
  python3 command_shot.py schema render

参数:
  command   执行的命令原文
  stdout    命令的标准输出
  stderr    命令的标准错误，可选
  prompt    提示符，默认 root@linux:~#
  theme     dark 或 light，默认 dark
  stripAnsi 是否去掉 ANSI 控制序列，默认 true
  out       HTML 输出路径
"""

import argparse
import html
import json
import re
import sys
from pathlib import Path

ANSI_RE = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)')

CSS = '''
  html {
    color-scheme: dark;
    --page-bg: #1e1f22;
    --term-bg: #1e1f22;
    --text: #d4d4d8;
    --prompt: #7ee787;
    --command: #e6edf3;
  }
  html[data-theme="light"] {
    color-scheme: light;
    --page-bg: #ffffff;
    --term-bg: #ffffff;
    --text: #24292f;
    --prompt: #116329;
    --command: #111111;
  }
  body { margin: 0; background: var(--page-bg); }
  .term {
    margin: 0;
    padding: 14px 16px;
    background: var(--term-bg);
    color: var(--text);
    font-family: "JetBrains Mono", "Cascadia Mono", Consolas, "Noto Sans Mono CJK SC", monospace;
    font-size: 13px;
    line-height: 1.6;
    white-space: pre-wrap;
    word-break: break-all;
  }
  .prompt { color: var(--prompt); }
  .command { color: var(--command); }
'''

SCHEMA = {
    'type': 'object',
    'properties': {
        'command': {'type': 'string', 'description': '执行的命令原文'},
        'stdout': {'type': 'string', 'description': '标准输出'},
        'stderr': {'type': 'string', 'description': '标准错误，可选'},
        'prompt': {'type': 'string', 'description': '提示符，默认 root@linux:~#'},
        'theme': {'type': 'string', 'enum': ['dark', 'light'], 'description': '默认 dark'},
        'stripAnsi': {'type': 'boolean', 'description': '去掉 ANSI 控制序列，默认 true'},
        'out': {'type': 'string', 'description': 'HTML 输出路径'},
    },
    'required': ['command', 'out'],
}

COMMANDS = {
    'render': {'description': '按 JSON 规格生成命令截图 HTML', 'schema': SCHEMA},
}

DEFAULT_PROMPT = 'root@linux:~#'


class ParamError(Exception):
    """参数或用法错误，退出码 2。"""


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub('', text)


def render(spec) -> str:
    strip = spec.get('stripAnsi', True)
    command = spec.get('command', '')
    stdout = spec.get('stdout', '') or ''
    stderr = spec.get('stderr', '') or ''
    if strip:
        command, stdout, stderr = strip_ansi(command), strip_ansi(stdout), strip_ansi(stderr)
    prompt = spec.get('prompt') or DEFAULT_PROMPT
    if stderr and stdout and not stdout.endswith('\n'):
        stderr = '\n' + stderr
    theme = spec.get('theme', 'dark')
    if theme not in ('dark', 'light'):
        theme = 'dark'
    return f'''<!DOCTYPE html>
<html lang="zh-CN" data-theme="{theme}"><head><meta charset="UTF-8"><style>{CSS}</style></head>
<body>
  <pre class="term"><span class="prompt">{html.escape(prompt, quote=False)}</span> <span class="command">{html.escape(command, quote=False)}</span>
{html.escape(stdout, quote=False)}{html.escape(stderr, quote=False)}</pre>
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
        prog='command_shot.py',
        description='远程命令截图页生成器：render；参数用 --json 或 --args-file，缺省读 stdin',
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
