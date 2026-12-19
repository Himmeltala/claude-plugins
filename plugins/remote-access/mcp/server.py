# @Author: Himmeltala
# @Date: 2026-11-30 11:00:33
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\remote-access\mcp\server.py
# @Description: remote-access MCP 服务，JSON-RPC over stdio

from __future__ import annotations

import json
import signal
import sys
import time
import traceback
from pathlib import Path

import log
import remote_tools
from common import ParamError

DEFAULT_PROTOCOL = "2025-06-18"
SUPPORTED_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


def _server_info() -> dict:
    manifest_path = Path(__file__).resolve().parents[1] / ".claude-plugin" / "plugin.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"name": "remote", "version": "0.0.0"}
    return {"name": "remote", "version": manifest.get("version", "0.0.0")}


SERVER_INFO = _server_info()


def _tool_text(text: str, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle_request(request: dict):
    if not isinstance(request, dict):
        return _error(None, -32600, "请求必须是 JSON 对象")
    if request.get("jsonrpc") != "2.0":
        return _error(None, -32600, "jsonrpc 必须是 2.0")
    if "id" not in request:
        return None
    request_id = request.get("id")
    if request_id is not None and (isinstance(request_id, bool) or not isinstance(request_id, (str, int, float))):
        return _error(None, -32600, "id 必须是字符串、数字或 null")
    method = request.get("method")
    if not isinstance(method, str) or not method:
        return _error(request_id, -32600, "method 必须是非空字符串")
    raw_params = request.get("params")
    if raw_params is not None and not isinstance(raw_params, dict):
        return _error(request_id, -32602, "params 必须是对象")
    params: dict = raw_params if isinstance(raw_params, dict) else {}

    if method == "initialize":
        # 规范：支持客户端版本则回同版本，不支持则回自己支持的最新版本
        version = params.get("protocolVersion")
        if version not in SUPPORTED_PROTOCOLS:
            version = DEFAULT_PROTOCOL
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
            "result": {"tools": [item["schema"] for item in remote_tools.TOOLS.values()]},
        }

    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name:
            return _error(request_id, -32602, "缺少参数 name")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        elif not isinstance(arguments, dict):
            return _error(request_id, -32602, "arguments 必须是对象")
        item = remote_tools.TOOLS.get(name)
        if item is None:
            log.log_event({"event": "tool_call", "tool": name, "isError": True, "error": "unknown_tool"})
            return _error(request_id, -32602, f"未知工具：{name}")
        started = time.monotonic()
        base = {"event": "tool_call", "tool": name, "alias": arguments.get("alias")}
        if log.debug_enabled():
            base["arguments"] = log.redact(json.dumps(arguments, ensure_ascii=False))[:1000]
        try:
            data = item["handler"](arguments)
        except ParamError as exc:
            # 规范把 Invalid arguments 列为协议错误，回 JSON-RPC -32602
            base.update({
                "durationMs": int((time.monotonic() - started) * 1000),
                "isError": True,
                "error": type(exc).__name__,
                "message": log.redact(str(exc))[:1000],
            })
            log.log_event(base)
            return _error(request_id, -32602, log.redact(str(exc))[:1000])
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
                "result": _tool_text(str(exc), True),
            }
        base.update(log.result_meta(data))
        base["durationMs"] = int((time.monotonic() - started) * 1000)
        base["isError"] = False
        if log.debug_enabled() and isinstance(data, dict):
            for key in ("stdout", "stderr", "output"):
                if data.get(key):
                    base[key] = log.redact(data[key])[:1000]
        log.log_event(base)
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": _tool_text(json.dumps(data, ensure_ascii=False)),
        }

    return _error(request_id, -32601, f"未知方法：{method}")


def _shutdown(*_args):
    raise SystemExit(0)


def main() -> None:
    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except json.JSONDecodeError:
                response = _error(None, -32700, "JSON 解析失败")
            else:
                try:
                    response = handle_request(request)
                except Exception as exc:
                    traceback.print_exc(file=sys.stderr)
                    request_id = request.get("id") if isinstance(request, dict) else None
                    response = _error(request_id, -32603, str(exc))
            if response is not None:
                sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    except (KeyboardInterrupt, BrokenPipeError):
        pass


if __name__ == "__main__":
    main()
