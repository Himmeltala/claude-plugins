"""
 * @Description: remote-access MCP 服务，JSON-RPC over stdio
 * @Author: Himmeltala
 * @Date: 2026-12-01
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-01
 * @FilePath: /plugins/remote-access/mcp/server.py
"""
from __future__ import annotations

import json
import sys
import traceback

import remote_tools

SERVER_INFO = {"name": "remote", "version": "0.1.0"}
DEFAULT_PROTOCOL = "2024-11-05"


def _tool_text(text: str, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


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
            "result": {"tools": [item["schema"] for item in remote_tools.TOOLS.values()]},
        }

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        item = remote_tools.TOOLS.get(name)
        if item is None:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": _tool_text(f"未知工具：{name}", True),
            }
        try:
            data = item["handler"](arguments)
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": _tool_text(str(exc), True),
            }
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": _tool_text(json.dumps(data, ensure_ascii=False)),
        }

    return _error(request_id, -32601, f"未知方法：{method}")


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = _error(None, -32700, "JSON 解析失败")
        else:
            response = handle_request(request)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
