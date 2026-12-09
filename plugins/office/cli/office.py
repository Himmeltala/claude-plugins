#!/usr/bin/env python3
# @Author: Himmeltala
# @Date: 2026-12-07 21:27:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-09 23:47:49
# @FilePath: \plugins\office\cli\office.py
# @Description: Office 命令行入口：列出工具、查看参数 schema、调用 Excel/Word/PDF 工具。

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import common
import runner


class ParamError(Exception):
    """参数或用法错误，退出码 2。"""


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
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ParamError(f"参数解析失败：{exc}") from exc
    if not isinstance(value, dict):
        raise ParamError("参数必须是 JSON 对象")
    return value


def main() -> int:
    errors = runner.import_errors()
    if errors:
        print("Office 工具缺少依赖：" + "；".join(errors), file=sys.stderr)
        return 2

    ap = argparse.ArgumentParser(
        prog="office.py",
        description="Office 工具命令行：<工具名> list schema <工具名>，参数用 --json 或 --args-file，缺省读 stdin",
    )
    ap.add_argument("tool", nargs="?", help="工具名，或 list / schema；省略时打印用法")
    ap.add_argument("item", nargs="?", help="schema 后的工具名")
    ap.add_argument("--json", help="参数 JSON 字符串；缺省从 stdin 读")
    ap.add_argument("--args-file", help="从文件读参数 JSON")
    ap.add_argument("--pretty", action="store_true", help="格式化输出 JSON")
    args = ap.parse_args()

    if not args.tool:
        ap.print_help()
        return 0

    if args.tool == "list":
        print_json([
            {"name": item["schema"]["name"],
             "description": item["schema"].get("description", "")}
            for item in runner.REGISTRY.values()
        ], args.pretty)
        return 0

    if args.tool == "schema":
        item = runner.REGISTRY.get(args.item)
        if item is None:
            raise ParamError(f"未知工具：{args.item}")
        print_json(item["schema"]["inputSchema"], True)
        return 0

    if args.tool not in runner.REGISTRY:
        raise ParamError(f"未知工具：{args.tool}")

    try:
        arguments = load_arguments(args)
    except (OSError, UnicodeDecodeError) as exc:
        raise ParamError(f"参数读取失败：{exc}") from exc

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
    try:
        sys.exit(main())
    except ParamError as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(130)
