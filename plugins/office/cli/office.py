#!/usr/bin/env python3
# @Author: Himmeltala
# @Date: 2026-12-07 21:27:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-08 13:39:33
# @FilePath: \plugins\office\cli\office.py
# @Description: Office 命令行入口：列出工具、查看参数 schema、调用 Excel/Word/PDF 工具。

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import common
import runner


def print_json(data, pretty: bool = False) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2 if pretty else None)
    sys.stdout.write(text + "\n")


def load_arguments(args) -> dict:
    if args.args_file:
        text = Path(args.args_file).read_text(encoding="utf-8")
    elif args.json is not None:
        text = args.json
    else:
        text = sys.stdin.read() if not sys.stdin.isatty() else ""
    text = text.strip()
    if not text:
        return {}
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("参数必须是 JSON 对象")
    return value


def main() -> int:
    errors = runner.import_errors()
    if errors:
        print("Office 工具缺少依赖：" + "；".join(errors), file=sys.stderr)
        return 2

    argv = sys.argv[1:]
    if argv and argv[0] == 'list':
        argv = ['--list'] + argv[1:]
    elif argv and argv[0] == 'schema' and len(argv) > 1:
        argv = ['--schema', argv[1]] + argv[2:]

    ap = argparse.ArgumentParser(
        prog="office.py",
        description="Office 工具命令行：list / schema / <工具名>",
    )
    ap.add_argument("tool", nargs="?", help="工具名；省略时用 list")
    ap.add_argument("--json", help="参数 JSON 字符串；缺省从 stdin 读")
    ap.add_argument("--args-file", help="从文件读参数 JSON")
    ap.add_argument("--schema", metavar="TOOL", help="打印指定工具的 inputSchema")
    ap.add_argument("--list", action="store_true", help="列出全部工具")
    ap.add_argument("--schemas", action="store_true", help="列出全部工具及完整 schema")
    ap.add_argument("--pretty", action="store_true", help="格式化输出 JSON")
    args = ap.parse_args(argv)

    if args.schema:
        item = runner.REGISTRY.get(args.schema)
        if item is None:
            print(f"未知工具：{args.schema}", file=sys.stderr)
            return 1
        print_json(item["schema"]["inputSchema"], args.pretty)
        return 0

    if args.list or args.schemas or not args.tool:
        if args.schemas:
            tools = [item["schema"] for item in runner.REGISTRY.values()]
        else:
            tools = [
                {"name": item["schema"]["name"],
                 "description": item["schema"].get("description", "")}
                for item in runner.REGISTRY.values()
            ]
        print_json(tools, args.pretty)
        return 0

    try:
        arguments = load_arguments(args)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"参数解析失败：{exc}", file=sys.stderr)
        return 1

    try:
        data = runner.call_tool(args.tool, arguments)
    except common.ToolError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print("工具执行失败，请查看日志", file=sys.stderr)
        return 1

    print_json(data, args.pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
