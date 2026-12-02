"""
 * @Description: MCP 工具层：入参解析、传输编排与工具 schema
 * @Author: Himmeltala
 * @Date: 2026-12-01
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-02
 * @FilePath: /plugins/remote-access/mcp/remote_tools.py
"""
from __future__ import annotations

import os
from pathlib import Path

import common
from common import HostConfig, ToolError
from policies import (
    SSH_CONNECTION_ERROR_EXIT,
    can_fallback_to_smb,
    check_timeout,
    guard_remote_overwrite,
)
from smb_transport import SmbTransport
from ssh_transport import SshTransport

DEFAULT_PORTS = [22, 445, 3389, 5985]


def _config_and_host(args: dict) -> HostConfig:
    config = common.load_config()
    alias = common.require_str(args, "alias")
    return common.resolve_host(alias, config)


def _ssh(host: HostConfig) -> SshTransport:
    return SshTransport(host)


def _smb(host: HostConfig) -> SmbTransport:
    return SmbTransport(host)


def tool_remote_hosts(args: dict):
    config = common.load_config()
    hosts = []
    for alias, entry in sorted((config.get("hosts") or {}).items()):
        hosts.append({
            "alias": alias,
            "os": entry.get("os", "linux"),
            "host": entry.get("host"),
            "port": entry.get("port", 22),
            "user": entry.get("user"),
            "transport": entry.get("transport", "auto"),
            "smbShare": entry.get("smb_share"),
        })
    return {"configPath": str(common.config_path()), "hosts": hosts}


def _parse_ports(value):
    if value is None:
        return DEFAULT_PORTS
    if isinstance(value, str):
        raw = [item.strip() for item in value.split(",") if item.strip()]
    elif isinstance(value, list):
        raw = value
    else:
        raise ToolError("参数 ports 必须是数组或逗号分隔字符串")
    ports = []
    for item in raw:
        try:
            port = int(item)
        except (TypeError, ValueError) as exc:
            raise ToolError(f"端口不是整数：{item}") from exc
        if port < 1 or port > 65535:
            raise ToolError(f"端口超出范围：{port}")
        ports.append(port)
    return ports or DEFAULT_PORTS


def tool_remote_probe(args: dict):
    alias = args.get("alias")
    if alias:
        config = common.load_config()
        host = common.resolve_host(common.require_str(args, "alias"), config).host
    else:
        host = common.require_str(args, "host")
    ports = _parse_ports(args.get("ports"))
    results = [{"port": port, "state": common.port_state(host, port)} for port in ports]
    return {"host": host, "ports": results}


def tool_remote_exec(args: dict):
    host = _config_and_host(args)
    if not host.can_exec():
        raise ToolError("Windows 主机未开启 OpenSSH，请先在桌面启用 sshd 并放行 22 端口")
    command = common.require_str(args, "command")
    shell = common.opt_str(args, "shell")
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    result = _ssh(host).exec(command, shell, timeout)
    data = {
        "alias": host.alias,
        "exitCode": result.exit_code,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "durationMs": result.duration_ms,
    }
    if result.exit_code == SSH_CONNECTION_ERROR_EXIT:
        if host.is_windows:
            data["hint"] = "Windows 主机未开启或无法连接 OpenSSH，请启用 sshd 并放行 22 端口"
        else:
            data["hint"] = "SSH 连接失败，确认 22 端口、SSH 服务与账号密码"
    return data


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def tool_remote_upload(args: dict):
    host = _config_and_host(args)
    local = Path(common.require_str(args, "local")).expanduser().resolve()
    if not local.exists():
        raise ToolError(f"本地路径不存在：{local}")
    remote = common.require_str(args, "remote")
    overwrite = common.opt_bool(args, "overwrite", False)
    create_dirs = common.opt_bool(args, "create_dirs", True)
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TRANSFER_TIMEOUT, 1, common.MAX_TIMEOUT)
    guard_timeout = check_timeout(timeout)
    scp_error = None
    if not host.smb_for_files:
        transport = _ssh(host)
        allow_unknown = host.can_fallback_to_smb()
        checked = guard_remote_overwrite(
            transport, remote, local.name, overwrite, guard_timeout, allow_unknown
        )
        if checked:
            if create_dirs:
                transport.ensure_dirs(remote, guard_timeout)
            result = transport.upload(local, remote, local.is_dir(), timeout)
            if result.exit_code == 0:
                return {
                    "alias": host.alias, "transport": "ssh", "local": str(local),
                    "remote": remote, "bytes": _size(local),
                }
            scp_error = f"SCP 上传失败（退出码 {result.exit_code}）：{result.stderr or result.stdout}"
            # 只在 SSH 连接类失败时回退 SMB；认证、路径、权限错误原样报出
            if not can_fallback_to_smb(host, result.exit_code):
                raise ToolError(scp_error)
        elif not host.can_fallback_to_smb():
            raise ToolError(f"无法确认远端文件是否存在，已拒绝上传：{remote}；确认可覆盖请传 overwrite=true")
    if local.is_dir():
        raise ToolError("SMB 上传不支持目录，请打包为文件或改用 SSH")
    transport = _smb(host)
    guard_remote_overwrite(transport, remote, local.name, overwrite, guard_timeout, False)
    if create_dirs:
        transport.ensure_dirs(remote, guard_timeout)
    result, share, remote_rel = transport.upload(local, remote, timeout)
    if result.exit_code != 0:
        message = f"SMB 上传失败：{result.stderr or result.stdout}"
        raise ToolError(f"{scp_error}；{message}" if scp_error else message)
    data = {
        "alias": host.alias, "transport": "smb", "share": share,
        "local": str(local), "remote": remote_rel, "bytes": local.stat().st_size,
    }
    if scp_error:
        data["scpError"] = scp_error
    return data


def tool_remote_download(args: dict):
    host = _config_and_host(args)
    remote = common.require_str(args, "remote")
    local = Path(common.require_str(args, "local")).expanduser().resolve()
    if local.is_dir():
        raise ToolError(f"本地路径是目录，请指定文件名：{local}")
    overwrite = common.opt_bool(args, "overwrite", False)
    if local.exists() and not overwrite:
        raise ToolError(f"本地文件已存在：{local}；需要覆盖请传 overwrite=true")
    local.parent.mkdir(parents=True, exist_ok=True)
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TRANSFER_TIMEOUT, 1, common.MAX_TIMEOUT)
    temp = local.parent / f".{local.name}.remote-tmp{os.getpid()}"
    scp_error = None
    try:
        if not host.smb_for_files:
            result = _ssh(host).download(remote, temp, timeout)
            if result.exit_code == 0 and temp.exists():
                os.replace(temp, local)
                return {
                    "alias": host.alias, "transport": "ssh", "remote": remote,
                    "local": str(local), "bytes": local.stat().st_size,
                    "sha256": common.sha256_file(local),
                }
            scp_error = f"SCP 下载失败（退出码 {result.exit_code}）：{result.stderr or result.stdout}"
            if not can_fallback_to_smb(host, result.exit_code):
                raise ToolError(scp_error)
        result, share, remote_rel = _smb(host).download(remote, temp, timeout)
        if result.exit_code != 0 or not temp.exists():
            message = f"SMB 下载失败：{result.stderr or result.stdout}"
            raise ToolError(f"{scp_error}；{message}" if scp_error else message)
        os.replace(temp, local)
        data = {
            "alias": host.alias, "transport": "smb", "share": share,
            "remote": remote_rel, "local": str(local), "bytes": local.stat().st_size,
            "sha256": common.sha256_file(local),
        }
        if scp_error:
            data["scpError"] = scp_error
        return data
    finally:
        if temp.exists():
            temp.unlink()


def tool_remote_list(args: dict):
    host = _config_and_host(args)
    path = common.opt_str(args, "path", ".") or "."
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    if host.is_windows and host.smb_for_files:
        result, share, remote_rel = _smb(host).list(path, timeout)
        return {
            "alias": host.alias, "transport": "smb", "share": share,
            "path": remote_rel, "exitCode": result.exit_code,
            "output": result.stdout or result.stderr,
        }
    result = _ssh(host).list(path, timeout)
    if can_fallback_to_smb(host, result.exit_code):
        smb_result, share, remote_rel = _smb(host).list(path, timeout)
        return {
            "alias": host.alias, "transport": "smb", "share": share,
            "path": remote_rel, "exitCode": smb_result.exit_code,
            "output": smb_result.stdout or smb_result.stderr,
        }
    return {
        "alias": host.alias, "transport": "ssh", "path": path,
        "exitCode": result.exit_code, "output": result.stdout or result.stderr,
    }


TOOLS = {
    "remote_hosts": {
        "schema": {
            "name": "remote_hosts",
            "description": "列出已配置的远程主机别名与连接信息，不返回密码。",
            "inputSchema": {"type": "object", "properties": {}},
        },
        "handler": tool_remote_hosts,
    },
    "remote_probe": {
        "schema": {
            "name": "remote_probe",
            "description": "探测主机的 SSH、SMB、RDP、WinRM 端口是否开放。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string", "description": "主机别名"},
                    "host": {"type": "string", "description": "直接指定 IP 或域名，与 alias 二选一"},
                    "ports": {"type": "array", "items": {"type": "integer"}, "description": "默认 22,445,3389,5985"},
                },
            },
        },
        "handler": tool_remote_probe,
    },
    "remote_exec": {
        "schema": {
            "name": "remote_exec",
            "description": "通过 SSH 在远程主机执行命令，返回退出码、标准输出与错误。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string", "description": "主机别名"},
                    "command": {"type": "string", "description": "远端命令"},
                    "shell": {"type": "string", "enum": ["cmd", "powershell"], "description": "Windows 主机可指定"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600, "description": "默认 30 秒"},
                },
                "required": ["alias", "command"],
            },
        },
        "handler": tool_remote_exec,
    },
    "remote_upload": {
        "schema": {
            "name": "remote_upload",
            "description": "上传文件：优先 SCP，Windows 未开 SSH 时回退 SMB；默认不覆盖远端同名文件。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "local": {"type": "string", "description": "本地文件或目录"},
                    "remote": {"type": "string", "description": "远端路径，Windows 可写 C:\\path\\file"},
                    "overwrite": {"type": "boolean", "description": "远端已存在时是否覆盖，默认 false"},
                    "create_dirs": {"type": "boolean", "description": "父目录不存在时自动创建，默认 true"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600, "description": "默认 300 秒"},
                },
                "required": ["alias", "local", "remote"],
            },
        },
        "handler": tool_remote_upload,
    },
    "remote_download": {
        "schema": {
            "name": "remote_download",
            "description": "下载文件：优先 SCP，Windows 未开 SSH 时回退 SMB；默认不覆盖本地文件。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "remote": {"type": "string", "description": "远端文件路径"},
                    "local": {"type": "string", "description": "本地保存路径"},
                    "overwrite": {"type": "boolean", "description": "本地已存在时是否覆盖，默认 false"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600, "description": "默认 300 秒"},
                },
                "required": ["alias", "remote", "local"],
            },
        },
        "handler": tool_remote_download,
    },
    "remote_list": {
        "schema": {
            "name": "remote_list",
            "description": "列出远端目录：SSH 用 ls/dir，SMB 用 smbclient ls。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "path": {"type": "string", "description": "远端目录，默认当前目录"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
                },
                "required": ["alias"],
            },
        },
        "handler": tool_remote_list,
    },
}
