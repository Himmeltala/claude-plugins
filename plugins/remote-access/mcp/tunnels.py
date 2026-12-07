# @Author: Himmeltala
# @Date: 2026-12-03 19:21:46
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\remote-access\mcp\tunnels.py
# @Description: SSH 本地端口转发（-L）进程管理

from __future__ import annotations

import atexit
import os
import subprocess
import threading
import time

import common
from common import HostConfig, ToolError
from ssh_transport import _auth_prefix, _common_opts, _port, _target


class Tunnel:
    def __init__(self, tunnel_id: str, alias: str, local_host: str, local_port: int,
                 remote_host: str, remote_port: int, process: subprocess.Popen):
        self.id = tunnel_id
        self.alias = alias
        self.local_host = local_host
        self.local_port = local_port
        self.remote_host = remote_host
        self.remote_port = remote_port
        self.process = process
        self.started_at = time.time()

    def describe(self) -> dict:
        return {
            "id": self.id,
            "alias": self.alias,
            "local": f"{self.local_host}:{self.local_port}",
            "remote": f"{self.remote_host}:{self.remote_port}",
            "pid": self.process.pid,
            "uptimeSeconds": int(time.time() - self.started_at),
            "running": self.process.poll() is None,
        }


_tunnels: dict[str, Tunnel] = {}
_lock = threading.Lock()
_seq = 0


def _next_id(alias: str) -> str:
    global _seq
    with _lock:
        _seq += 1
        return f"{alias}-{_seq}"


def start(host: HostConfig, local_host: str, local_port: int,
          remote_host: str, remote_port: int, timeout: float = 5.0) -> dict:
    if local_port < 1 or local_port > 65535 or remote_port < 1 or remote_port > 65535:
        raise ToolError("端口必须在 1-65535 之间")
    if common.port_state("127.0.0.1", local_port) == "open":
        raise ToolError(f"本地端口已被占用：{local_host}:{local_port}")
    auth, env = _auth_prefix(host)
    if host.is_windows:
        raise ToolError("SSH 隧道暂只支持 Linux 主机")
    argv = auth + ["ssh"] + _common_opts(host) + [
        "-N",
        "-L", f"{local_host}:{local_port}:{remote_host}:{remote_port}",
        "-p", _port(host),
        _target(host),
    ]
    process = subprocess.Popen(
        argv,
        env={**os.environ, **env} if env else None,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process.poll() is not None:
            raise ToolError("SSH 隧道启动失败，进程已退出")
        if common.port_state("127.0.0.1", local_port) == "open":
            tunnel = Tunnel(_next_id(host.alias), host.alias, local_host, local_port,
                            remote_host, remote_port, process)
            with _lock:
                _tunnels[tunnel.id] = tunnel
            return tunnel.describe()
        time.sleep(0.2)
    stop_process(process)
    raise ToolError(f"SSH 隧道未在 {timeout:.0f} 秒内就绪")


def list_tunnels() -> list[dict]:
    with _lock:
        for tunnel_id, tunnel in list(_tunnels.items()):
            if tunnel.process.poll() is not None:
                _tunnels.pop(tunnel_id, None)
        return [item.describe() for item in _tunnels.values()]


def stop(tunnel_id: str) -> dict:
    with _lock:
        tunnel = _tunnels.pop(tunnel_id, None)
    if tunnel is None:
        raise ToolError(f"隧道不存在：{tunnel_id}")
    stop_process(tunnel.process)
    return {"id": tunnel_id, "stopped": True}


def stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()


@atexit.register
def _cleanup() -> None:
    with _lock:
        values = list(_tunnels.values())
        _tunnels.clear()
    for tunnel in values:
        stop_process(tunnel.process)
