# @Author: Himmeltala
# @Date: 2026-12-07 21:27:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-08 13:39:33
# @FilePath: \plugins\office\cli\runner.py
# @Description: 工具注册与执行入口，供 CLI 调用，负责日志与错误收敛。

from __future__ import annotations

import json
import sys
import time
import traceback

import common
import log

try:
    import excel
except ImportError as exc:  # pragma: no cover - 依赖缺失时由 CLI 报错
    excel = None
    EXCEL_IMPORT_ERROR = exc
else:
    EXCEL_IMPORT_ERROR = None

try:
    import word
except ImportError as exc:  # pragma: no cover
    word = None
    WORD_IMPORT_ERROR = exc
else:
    WORD_IMPORT_ERROR = None

try:
    import pdf
except ImportError as exc:  # pragma: no cover
    pdf = None
    PDF_IMPORT_ERROR = exc
else:
    PDF_IMPORT_ERROR = None


def import_errors() -> list[str]:
    errors = []
    if EXCEL_IMPORT_ERROR is not None:
        errors.append(f"excel: {EXCEL_IMPORT_ERROR}")
    if WORD_IMPORT_ERROR is not None:
        errors.append(f"word: {WORD_IMPORT_ERROR}")
    if PDF_IMPORT_ERROR is not None:
        errors.append(f"pdf: {PDF_IMPORT_ERROR}")
    return errors


def build_registry() -> dict:
    registry = {}
    for module in (word, excel, pdf):
        if module is None:
            continue
        for name, item in module.TOOLS.items():
            if name in registry:
                raise RuntimeError(f"工具名称重复：{name}")
            registry[name] = item
    return registry


REGISTRY = build_registry()


def call_tool(name: str, arguments: dict) -> dict:
    """执行一个工具，返回结果字典。未知工具或 ToolError 原样抛出。"""
    if name not in REGISTRY:
        log.log_event({"event": "tool_call", "tool": name, "isError": True,
                       "error": "unknown_tool"})
        raise common.ToolError(f"未知工具：{name}")
    if not isinstance(arguments, dict):
        raise common.ToolError("参数必须是 JSON 对象")

    started = time.monotonic()
    base = {
        "event": "tool_call",
        "tool": name,
        "path": arguments.get("path") or arguments.get("output"),
    }
    if log.debug_enabled():
        base["arguments"] = log.redact(json.dumps(arguments, ensure_ascii=False))[:1000]
    try:
        data = REGISTRY[name]["handler"](arguments)
    except common.ToolError as exc:
        base.update({
            "durationMs": int((time.monotonic() - started) * 1000),
            "isError": True,
            "error": "ToolError",
            "message": log.redact(str(exc))[:1000],
        })
        log.log_event(base)
        raise
    except Exception:
        traceback.print_exc(file=sys.stderr)
        base.update({
            "durationMs": int((time.monotonic() - started) * 1000),
            "isError": True,
            "error": "InternalError",
            "message": "工具执行失败，请查看日志",
        })
        log.log_event(base)
        raise RuntimeError("工具执行失败，请查看日志") from None

    base.update(log.result_meta(data))
    base["durationMs"] = int((time.monotonic() - started) * 1000)
    base["isError"] = False
    if log.debug_enabled() and isinstance(data, dict) and data.get("warnings"):
        base["warnings"] = log.redact(json.dumps(data["warnings"], ensure_ascii=False))[:1000]
    log.log_event(base)
    return data
