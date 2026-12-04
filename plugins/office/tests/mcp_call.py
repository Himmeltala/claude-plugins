# 以 stdio JSON-RPC 驱动 mcp/server.py：mcp_call.py <tool> '<json-args>'
# 把 MCP 返回原文写到 stdout；非零退出表示工具报 isError。
import json
import os
import subprocess
import sys

SERVER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp", "server.py")


def rpc(proc, method, params=None, rid=None):
    if rid is None:
        rid = 1
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    return json.loads(line)


def main():
    tool = sys.argv[1]
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    proc = subprocess.Popen(
        [sys.executable, SERVER],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        rpc(proc, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {}}, rid=1)
        response = rpc(proc, "tools/call", {"name": tool, "arguments": args}, rid=2)
        result = response["result"]
        print(result["content"][0]["text"])
        sys.exit(1 if result.get("isError") else 0)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        stderr = proc.stderr.read()
        if stderr.strip():
            print("---- stderr ----\n" + stderr.strip(), file=sys.stderr)


if __name__ == "__main__":
    main()
