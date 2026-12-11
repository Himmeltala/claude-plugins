#!/usr/bin/env python3

# @Author: Himmeltala
# @Date: 2026-12-11 13:10:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-11 13:40:00
# @FilePath: \plugins\http-debug\cli\http_shot.py
# @Description: 接口调试证据截图页生成器，按 JSON 规格输出 Postman 风格请求/响应 HTML。

"""接口调试证据截图页生成器。

用法:
  python3 http_shot.py render --json '{"url": "...", "method": "POST", "status": 200, "out": "/tmp/api.html"}'
  python3 http_shot.py list
  python3 http_shot.py schema render

参数:
  url               请求地址，必填
  method            HTTP 方法，默认 GET
  title             页签文字，默认 "METHOD URL"
  requestHeaders    请求头对象，可选
  requestBody       请求体字符串，可选
  status            响应状态码，可选
  statusText        状态说明，可选
  elapsedMs         耗时毫秒，可选
  responseHeaders   响应头对象，可选
  responseBody      响应体字符串，可选
  mark              红框目标：request / response / status，可选
  theme             dark 或 light，默认 dark
  out               HTML 输出路径，必填
"""

import argparse
import html
import json
import re
import sys
from pathlib import Path

CSS = '''
  html {
    color-scheme: dark;
    --page-bg: #1c1c1c;
    --top-bg: #2b2b2b;
    --top-border: #3a3a3a;
    --tabbar-bg: #212121;
    --tab-active: #2b2b2b;
    --tab-color: #b8b8b8;
    --text: #e6e6e6;
    --label: #909090;
    --panel-bg: #262626;
    --panel-border: #383838;
    --input-bg: #1f1f1f;
    --code-bg: #1f1f1f;
    --row-even: #2a2a2a;
    --ok: #6bbe82;
    --warn: #e3a33c;
    --err: #f0616d;
    --key: #c678dd;
    --str: #98c379;
    --num: #d19a66;
    --lit: #56b6c2;
  }
  html[data-theme="light"] {
    color-scheme: light;
    --page-bg: #f7f7f7;
    --top-bg: #fff;
    --top-border: #dcdcdc;
    --tabbar-bg: #f2f2f2;
    --tab-active: #fff;
    --tab-color: #555;
    --text: #242424;
    --label: #7a7a7a;
    --panel-bg: #fff;
    --panel-border: #e0e0e0;
    --input-bg: #fff;
    --code-bg: #fbfbfb;
    --row-even: #f6f6f6;
    --ok: #2f9e44;
    --warn: #b26a00;
    --err: #d6336c;
    --key: #9c36b5;
    --str: #2f9e44;
    --num: #e8590c;
    --lit: #0c8599;
  }
  body { font-family: "Noto Sans CJK SC", "Noto Sans CJK TC", -apple-system, sans-serif; margin: 0; background: var(--page-bg); color: var(--text); }
  .topbar { display: flex; align-items: center; gap: 10px; background: var(--top-bg); border-bottom: 1px solid var(--top-border); padding: 8px 14px; font-size: 13px; font-weight: 600; }
  .topbar .dot { width: 10px; height: 10px; background: var(--warn); border-radius: 50%; }
  .tabbar { display: flex; background: var(--tabbar-bg); border-bottom: 1px solid var(--top-border); padding: 0 12px; font-size: 12px; }
  .tab { padding: 7px 14px; color: var(--tab-color); border-right: 1px solid var(--panel-border); }
  .tab.active { background: var(--tab-active); color: var(--text); border-top: 2px solid var(--warn); margin-top: -2px; }
  .workspace { padding: 12px 14px; }
  .urlbar { display: flex; align-items: stretch; border: 1px solid var(--panel-border); background: var(--input-bg); border-radius: 3px; overflow: hidden; margin-bottom: 10px; }
  .method { display: flex; align-items: center; padding: 7px 12px; font-weight: 700; font-size: 13px; border-right: 1px solid var(--panel-border); min-width: 74px; justify-content: center; }
  .method.get { color: var(--ok); }
  .method.post { color: var(--warn); }
  .method.put { color: #4c8dff; }
  .method.patch { color: var(--key); }
  .method.delete { color: var(--err); }
  .method.head, .method.options { color: var(--label); }
  .url { flex: 1; display: flex; align-items: center; padding: 7px 12px; font-size: 13px; word-break: break-all; }
  .send { display: flex; align-items: center; padding: 7px 18px; background: #2d6cdf; color: #fff; font-size: 13px; font-weight: 600; }
  .meta-row { display: flex; gap: 14px; align-items: center; margin-bottom: 8px; font-size: 12px; color: var(--label); }
  .status { font-weight: 700; padding: 2px 8px; border-radius: 3px; }
  .status.ok { color: var(--ok); background: rgba(107, 190, 130, .12); }
  .status.warn { color: var(--warn); background: rgba(227, 163, 60, .12); }
  .status.err { color: var(--err); background: rgba(240, 97, 109, .12); }
  .subtabs { display: flex; gap: 18px; border-bottom: 1px solid var(--panel-border); font-size: 12px; color: var(--tab-color); margin-bottom: 0; padding: 0 2px; }
  .subtabs span { padding: 6px 2px; }
  .subtabs span.active { color: var(--text); border-bottom: 2px solid var(--warn); }
  .panel { background: var(--panel-bg); border: 1px solid var(--panel-border); border-top: none; }
  .panel > pre { margin: 0; padding: 10px 12px; font-size: 12px; line-height: 1.55; white-space: pre-wrap; word-break: break-all; background: var(--code-bg); font-family: "JetBrains Mono", "Noto Sans Mono CJK SC", monospace; }
  table { border-collapse: collapse; width: 100%; font-size: 12px; }
  th { text-align: left; font-weight: 600; color: var(--label); background: var(--top-bg); border-bottom: 1px solid var(--panel-border); padding: 5px 10px; }
  td { border-bottom: 1px solid var(--panel-border); padding: 5px 10px; word-break: break-all; }
  tr:nth-child(even) td { background: var(--row-even); }
  .k { color: var(--key); }
  .s { color: var(--str); }
  .n { color: var(--num); }
  .l { color: var(--lit); }
  .mark { outline: 2px solid var(--err); outline-offset: -2px; }
  .section { margin-bottom: 14px; }
'''

SCHEMA = {
    'type': 'object',
    'properties': {
        'url': {'type': 'string', 'description': '请求地址'},
        'method': {'type': 'string', 'description': 'HTTP 方法，默认 GET'},
        'title': {'type': 'string', 'description': '页签文字，默认 "METHOD URL"'},
        'requestHeaders': {'type': 'object', 'description': '请求头'},
        'requestBody': {'type': 'string', 'description': '请求体'},
        'status': {'type': 'number', 'description': '响应状态码'},
        'statusText': {'type': 'string', 'description': '状态说明'},
        'elapsedMs': {'type': 'number', 'description': '耗时毫秒'},
        'responseHeaders': {'type': 'object', 'description': '响应头'},
        'responseBody': {'type': 'string', 'description': '响应体'},
        'mark': {'type': 'string', 'enum': ['request', 'response', 'status'], 'description': '红框目标'},
        'theme': {'type': 'string', 'enum': ['dark', 'light'], 'description': '默认 dark'},
        'out': {'type': 'string', 'description': 'HTML 输出路径'},
    },
    'required': ['url', 'out'],
}

COMMANDS = {
    'render': {'description': '按 JSON 规格生成 Postman 风格接口证据 HTML', 'schema': SCHEMA},
}

TOKEN_PATTERN = re.compile(
    r'("(?:\\.|[^"\\])*")(\s*:)|("(?:\\.|[^"\\])*")|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)')


class ParamError(Exception):
    """参数或用法错误，退出码 2。"""


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def pretty_body(text):
    if text is None:
        return None
    if not isinstance(text, str):
        text = json.dumps(text, ensure_ascii=False, indent=2)
    stripped = text.strip()
    if stripped[:1] in ('{', '['):
        try:
            return json.dumps(json.loads(stripped), ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            return text
    return text


def highlight(text) -> str:
    if text is None:
        return ''
    result = []
    last = 0
    for match in TOKEN_PATTERN.finditer(text):
        result.append(esc(text[last:match.start()]))
        key, colon, string, literal, number = match.groups()
        if key is not None:
            result.append(f'<span class="k">{esc(key)}</span>{esc(colon or "")}')
        elif string is not None:
            result.append(f'<span class="s">{esc(string)}</span>')
        elif literal is not None:
            result.append(f'<span class="l">{esc(literal)}</span>')
        else:
            result.append(f'<span class="n">{esc(number)}</span>')
        last = match.end()
    result.append(esc(text[last:]))
    return ''.join(result)


def body_html(value) -> str:
    text = pretty_body(value)
    return '' if text is None else highlight(text)


def headers_table(headers) -> str:
    if not headers:
        return ''
    rows = ''.join(
        f'<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>' for k, v in headers.items())
    return f'<table><tr><th>Key</th><th>Value</th></tr>{rows}</table>'


def status_class(status) -> str:
    if not isinstance(status, (int, float)):
        return ''
    if status >= 400:
        return 'err'
    if status >= 300:
        return 'warn'
    return 'ok'


def mark_class(kind, target) -> str:
    return ' mark' if kind == target else ''


def render(spec) -> str:
    method = (spec.get('method') or 'GET').upper()
    url = spec['url']
    title = spec.get('title') or f'{method} {url}'
    theme = spec.get('theme', 'dark')
    if theme not in ('dark', 'light'):
        theme = 'dark'

    status = spec.get('status')
    status_html = ''
    if status is not None:
        suffix = f' {esc(spec.get("statusText"))}' if spec.get('statusText') else ''
        status_html = f'<span class="status {status_class(status)}{mark_class(spec.get("mark"), "status")}">{esc(status)}{suffix}</span>'

    elapsed = f'<span>{esc(spec.get("elapsedMs"))} ms</span>' if spec.get('elapsedMs') is not None else ''
    received = spec.get('responseBody')
    size = f'<span>{len(str(received).encode("utf-8"))} B</span>' if received is not None else ''

    request_table = headers_table(spec.get('requestHeaders'))
    request_body = body_html(spec.get('requestBody'))
    response_table = headers_table(spec.get('responseHeaders'))
    response_body = body_html(received)

    request_panel = ''
    if request_table or request_body:
        request_panel = f'''<div class="section{mark_class(spec.get("mark"), "request")}">
  <div class="subtabs"><span class="active">请求</span><span>Headers</span><span>Body</span></div>
  <div class="panel">{request_table}<pre>{request_body}</pre></div>
</div>'''
    response_panel = ''
    if status_html or response_table or response_body:
        response_panel = f'''<div class="section">
  <div class="meta-row"><span>Response</span>{status_html}{elapsed}{size}</div>
  <div class="subtabs"><span class="active">Body</span><span>Headers</span></div>
  <div class="panel{mark_class(spec.get("mark"), "response")}"><pre>{response_body}</pre>{response_table}</div>
</div>'''

    return f'''<!DOCTYPE html>
<html lang="zh-CN" data-theme="{theme}"><head><meta charset="UTF-8"><style>{CSS}</style></head>
<body>
  <div class="topbar"><span class="dot"></span>http-debug</div>
  <div class="tabbar"><span class="tab active">{esc(title)}</span></div>
  <div class="workspace">
    <div class="urlbar"><span class="method {esc(method.lower())}">{esc(method)}</span><span class="url">{esc(url)}</span><span class="send">Send</span></div>
    {request_panel}
    {response_panel}
  </div>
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
        prog='http_shot.py',
        description='接口调试证据截图页生成器：render；参数用 --json 或 --args-file，缺省读 stdin',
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
