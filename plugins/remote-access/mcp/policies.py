# @Author: Himmeltala
# @Date: 2026-12-02 09:33:14
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\remote-access\mcp\policies.py
# @Description: 传输策略：覆盖保护、回退判定与超时上限

from __future__ import annotations

from common import HostConfig, ToolError

SSH_CONNECTION_ERROR_EXIT = 255
CHECK_TIMEOUT_LIMIT = 30


def check_timeout(transfer_timeout: int) -> int:
    return min(transfer_timeout, CHECK_TIMEOUT_LIMIT)


def _overwrite_error(remote: str) -> ToolError:
    return ToolError(f"远端文件已存在：{remote}；需要覆盖请传 overwrite=true")


def guard_remote_overwrite(
    transport, remote: str, local_name: str, overwrite: bool, timeout: int, allow_unknown: bool
) -> bool:
    """返回 True 表示可以继续上传；False 表示无法确认，由调用方决定是否回退。"""
    if overwrite:
        return True
    kind = transport.kind(remote, timeout)
    if kind == "dir":
        kind = transport.kind(transport.join(remote, local_name), timeout)
    if kind in ("file", "exists"):
        raise _overwrite_error(remote)
    if kind == "unknown":
        if allow_unknown:
            return False
        raise ToolError(f"无法确认远端文件是否存在，已拒绝上传：{remote}；确认可覆盖请传 overwrite=true")
    return True


def can_fallback_to_smb(host: HostConfig, exit_code: int) -> bool:
    return exit_code == SSH_CONNECTION_ERROR_EXIT and host.can_fallback_to_smb()
