from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

import common
import log

_IMPORT_ERRORS = []

try:
    import excel
except ImportError as exc:
    excel = None
    _IMPORT_ERRORS.append(f"excel: {exc}")

try:
    import word
except ImportError as exc:
    word = None
    _IMPORT_ERRORS.append(f"word: {exc}")

DEFAULT_PROTOCOL = "2024-11-05"


def _server_info() -> dict:
    manifest_path = Path(__file__).resolve().parents[1] / ".claude-plugin" / "plugin.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"name": "docs", "version": "0.0.0"}
    return {"name": "docs", "version": manifest.get("version", "0.0.0")}


SERVER_INFO = _server_info()


def build_registry() -> dict:
    registry = {}
    for module in (word, excel):
        if module is None:
            continue
        for name, item in module.TOOLS.items():
            if name in registry:
                raise RuntimeError(f"工具名称重复：{name}")
            registry[name] = item
    return registry


REGISTRY = build_registry()


def _tool_text(text: str, is_error: bool = False) -> dict:
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


def _error(request_id, code: int, message: str) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def handle_request(request: dict):
    if not isinstance(request, dict):
        return _error(None, -32600, "请求必须是 JSON 对象")
    if "id" not in request:
        return None
    request_id = request.get("id")
    method = request.get("method")
    params = request.get("params") or {}

    if method == "initialize":
        version = params.get("protocolVersion") or DEFAULT_PROTOCOL
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"tools": [item["schema"] for item in REGISTRY.values()]},
        }

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if name not in REGISTRY:
            log.log_event({"event": "tool_call", "tool": name, "isError": True, "error": "unknown_tool"})
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": _tool_text(f"未知工具：{name}", True),
            }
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
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": _tool_text(str(exc), True),
            }
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            base.update({
                "durationMs": int((time.monotonic() - started) * 1000),
                "isError": True,
                "error": type(exc).__name__,
                "message": log.redact(str(exc))[:1000],
            })
            log.log_event(base)
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": _tool_text("工具执行失败，请查看 MCP 服务日志", True),
            }
        base.update(log.result_meta(data))
        base["durationMs"] = int((time.monotonic() - started) * 1000)
        base["isError"] = False
        if log.debug_enabled() and isinstance(data, dict) and data.get("warnings"):
            base["warnings"] = log.redact(json.dumps(data["warnings"], ensure_ascii=False))[:1000]
        log.log_event(base)
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": _tool_text(json.dumps(data, ensure_ascii=False)),
        }

    return _error(request_id, -32601, f"未知方法：{method}")


def main() -> None:
    if _IMPORT_ERRORS:
        print("Office MCP 缺少依赖：" + "；".join(_IMPORT_ERRORS), file=sys.stderr)
        sys.exit(2)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = _error(None, -32700, "JSON 解析失败")
        else:
            if isinstance(request, dict) and "method" in request and "id" not in request:
                response = None
            else:
                response = handle_request(request)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
