# @Author: Himmeltala
# @Date: 2026-12-01 11:56:58
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\remote-access\mcp\remote_tools.py
# @Description: MCP 工具层：入参解析、传输编排与工具 schema

from __future__ import annotations

import os
import shlex
import time
from pathlib import Path

import common
import tunnels
from common import HostConfig, ParamError, ToolError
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
        raise ParamError("参数 ports 必须是数组或逗号分隔字符串")
    ports = []
    for item in raw:
        try:
            port = int(item)
        except (TypeError, ValueError) as exc:
            raise ParamError(f"端口不是整数：{item}") from exc
        if port < 1 or port > 65535:
            raise ParamError(f"端口超出范围：{port}")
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
    strip_ansi = common.opt_bool(args, "strip_ansi", False)
    result = _ssh(host).exec(command, shell, timeout)
    stdout, stderr = result.stdout, result.stderr
    if strip_ansi:
        stdout, stderr = common.strip_ansi(stdout), common.strip_ansi(stderr)
    data = {
        "alias": host.alias,
        "exitCode": result.exit_code,
        "stdout": stdout,
        "stderr": stderr,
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


def _local_sha256(path: Path) -> str | None:
    return common.sha256_file(path) if path.is_file() else None


def tool_remote_upload(args: dict):
    host = _config_and_host(args)
    local = Path(common.require_str(args, "local")).expanduser().resolve()
    if not local.exists():
        raise ToolError(f"本地路径不存在：{local}")
    remote = common.require_str(args, "remote")
    overwrite = common.opt_bool(args, "overwrite", False)
    create_dirs = common.opt_bool(args, "create_dirs", True)
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TRANSFER_TIMEOUT, 1, common.MAX_TRANSFER_TIMEOUT)
    guard_timeout = check_timeout(timeout)
    if_changed = common.opt_bool(args, "if_changed", False)
    backup = common.opt_bool(args, "backup", False)
    if backup and host.smb_for_files:
        raise ToolError("SMB 上传不支持 backup，请改用 SSH")
    if if_changed:
        if local.is_dir():
            raise ToolError("if_changed 只支持单文件上传")
        if host.smb_for_files:
            raise ToolError("SMB 传输不支持 if_changed，请用 SSH")
        transport = _ssh(host)
        kind = transport.kind(remote, guard_timeout)
        target = transport.join(remote, local.name) if kind == "dir" else remote
        remote_hash = transport.sha256(target, guard_timeout).stdout.strip().lower()
        local_hash = common.sha256_file(local)
        if kind == "file" and len(remote_hash) == 64 and remote_hash == local_hash:
            return {
                "alias": host.alias, "transport": "ssh", "local": str(local),
                "remote": target, "bytes": local.stat().st_size,
                "skipped": True, "reason": "内容相同，未上传", "sha256": local_hash,
            }
        # 内容不同视为显式要求更新，跳过覆盖保护
        overwrite = overwrite or kind == "file"
    scp_error = None
    if not host.smb_for_files:
        transport = _ssh(host)
        allow_unknown = host.can_fallback_to_smb()
        checked = guard_remote_overwrite(
            transport, remote, local.name, overwrite, guard_timeout, allow_unknown
        )
        if checked:
            backup_path = None
            if backup:
                if host.is_windows:
                    raise ToolError("backup 暂只支持 Linux SSH")
                kind = transport.kind(remote, guard_timeout)
                target = transport.join(remote, local.name) if kind == "dir" else remote
                if kind == "file":
                    backup_path = f"{target}.bak_{time.strftime('%Y%m%d_%H%M%S')}"
                    command = f"cp -a -- {shlex.quote(target)} {shlex.quote(backup_path)}"
                    backup_result = transport.exec(command, None, guard_timeout)
                    if backup_result.exit_code != 0:
                        raise ToolError(f"备份远端文件失败：{backup_result.stderr or backup_result.stdout}")
            if create_dirs:
                transport.ensure_dirs(remote, guard_timeout)
            result = transport.upload(local, remote, local.is_dir(), timeout)
            if result.exit_code == 0:
                data = {
                    "alias": host.alias, "transport": "ssh", "local": str(local),
                    "remote": remote, "bytes": _size(local),
                    "sha256": _local_sha256(local),
                }
                if backup_path:
                    data["backup"] = backup_path
                return data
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
        "sha256": _local_sha256(local),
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
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TRANSFER_TIMEOUT, 1, common.MAX_TRANSFER_TIMEOUT)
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


def _exec_host(args: dict) -> HostConfig:
    host = _config_and_host(args)
    if not host.can_exec():
        raise ToolError("Windows 主机未开启 OpenSSH，请先在桌面启用 sshd 并放行 22 端口")
    return host


def tool_remote_spawn(args: dict):
    host = _exec_host(args)
    command = common.require_str(args, "command")
    log_path = common.opt_str(args, "log")
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    info = _ssh(host).spawn(command, log_path, timeout)
    data = {"alias": host.alias, "command": command, **info}
    if host.is_windows:
        data["note"] = "Windows 用 WMI 创建进程，不随 SSH 断开；进程身份是登录用户，输出合并写入 logPath"
    return data


def tool_remote_tail(args: dict):
    host = _exec_host(args)
    path = common.require_str(args, "path")
    lines = common.opt_int(args, "lines", 50, 1, 5000)
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    strip_ansi = common.opt_bool(args, "strip_ansi", False)
    result = _ssh(host).tail(path, lines, timeout)
    output = result.stdout or result.stderr
    if strip_ansi:
        output = common.strip_ansi(output)
    return {
        "alias": host.alias, "path": path, "exitCode": result.exit_code,
        "output": output, "durationMs": result.duration_ms,
    }


def tool_remote_kill(args: dict):
    host = _exec_host(args)
    pid = args.get("pid")
    if isinstance(pid, bool) or not isinstance(pid, int) or pid < 1:
        raise ParamError("参数 pid 必须是正整数")
    force = common.opt_bool(args, "force", False)
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    result = _ssh(host).kill(pid, force, timeout)
    return {
        "alias": host.alias, "pid": pid, "force": force,
        "exitCode": result.exit_code,
        "output": result.stdout or result.stderr,
    }


def tool_remote_ports(args: dict):
    host = _exec_host(args)
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    result = _ssh(host).ports(timeout)
    return {
        "alias": host.alias, "exitCode": result.exit_code,
        "output": common.strip_ansi(result.stdout or result.stderr),
    }


def _require_pid(args: dict) -> int:
    pid = args.get("pid")
    if isinstance(pid, bool) or not isinstance(pid, int) or pid < 1:
        raise ParamError("参数 pid 必须是正整数")
    return pid


def tool_remote_wait(args: dict):
    host = _exec_host(args)
    pid = _require_pid(args)
    seconds = common.opt_int(args, "timeout", 60, 1, 570)
    log_path = common.opt_str(args, "log")
    lines = common.opt_int(args, "lines", 20, 1, 5000)
    transport = _ssh(host)
    result = transport.wait(pid, seconds, min(seconds + 30, common.MAX_TIMEOUT))
    output = result.stdout.strip()
    status = "exited" if "exited" in output else "timeout" if "timeout" in output else "unknown"
    data = {"alias": host.alias, "pid": pid, "status": status,
            "waitedSeconds": seconds, "exitCode": result.exit_code}
    if log_path:
        tail = transport.tail(log_path, lines, common.DEFAULT_TIMEOUT)
        data["log"] = common.strip_ansi(tail.stdout or tail.stderr)
    return data


def tool_remote_service(args: dict):
    host = _exec_host(args)
    action = common.require_str(args, "action")
    name = common.opt_str(args, "name")
    if action != "list" and not name:
        raise ToolError("该动作需要 name")
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    result = _ssh(host).service(action, name or "", timeout)
    data = {"alias": host.alias, "action": action, "name": name,
            "exitCode": result.exit_code,
            "output": common.strip_ansi(result.stdout or result.stderr)}
    wait_port = common.opt_int(args, "wait_port", 0, 0, 65535)
    if wait_port:
        wait_timeout = common.opt_int(args, "wait_timeout", 30, 1, 570)
        started = time.monotonic()
        probe = _ssh(host).wait_port(wait_port, wait_timeout,
                                     min(wait_timeout + 30, common.MAX_TIMEOUT))
        output = (probe.stdout or "").strip()
        data["waitPort"] = wait_port
        data["portOpen"] = probe.exit_code == 0 or "open" in output
        data["waitMs"] = int((time.monotonic() - started) * 1000)
    return data


def tool_remote_schtask(args: dict):
    host = _exec_host(args)
    action = common.require_str(args, "action")
    name = common.opt_str(args, "name")
    if action != "list" and not name:
        raise ToolError("该动作需要 name")
    command = common.opt_str(args, "command")
    trigger = common.opt_str(args, "trigger")
    start_time = common.opt_str(args, "start_time")
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    result = _ssh(host).schtask(action, name or "", command, trigger, start_time, timeout)
    return {"alias": host.alias, "action": action, "name": name,
            "exitCode": result.exit_code,
            "output": common.strip_ansi(result.stdout or result.stderr)}


def tool_remote_tunnel_start(args: dict):
    host = _config_and_host(args)
    local_port = common.opt_int(args, "local_port", 0, 0, 65535)
    remote_port = common.opt_int(args, "remote_port", 0, 0, 65535)
    if not local_port or not remote_port:
        raise ParamError("local_port 和 remote_port 必填，范围 1-65535")
    local_host = common.opt_str(args, "local_host", "127.0.0.1") or "127.0.0.1"
    remote_host = common.opt_str(args, "remote_host", "127.0.0.1") or "127.0.0.1"
    timeout = common.opt_int(args, "timeout", 5, 1, 60)
    return tunnels.start(host, local_host, local_port, remote_host, remote_port, timeout)


def tool_remote_tunnel_list(args: dict):
    return {"tunnels": tunnels.list_tunnels()}


def tool_remote_tunnel_stop(args: dict):
    tunnel_id = common.require_str(args, "id")
    return tunnels.stop(tunnel_id)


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
                    "strip_ansi": {"type": "boolean", "description": "去掉终端控制序列，默认 false"},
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
                    "if_changed": {"type": "boolean", "description": "内容相同则跳过上传；不同则覆盖。仅 SSH 单文件"},
                    "backup": {"type": "boolean", "description": "覆盖前把远端原文件备份为 <文件名>.bak_时间戳；仅 Linux SSH"},
                    "create_dirs": {"type": "boolean", "description": "父目录不存在时自动创建，默认 true"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 3600, "description": "默认 300 秒，大文件可放宽到 3600 秒"},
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
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 3600, "description": "默认 300 秒，大文件可放宽到 3600 秒"},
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
    "remote_spawn": {
        "schema": {
            "name": "remote_spawn",
            "description": "后台启动长任务，立即返回进程号与日志路径；用 remote_tail 看进度、remote_kill 结束。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "command": {"type": "string", "description": "远端命令，Linux 走 sh -c，Windows 走 cmd /c"},
                    "log": {"type": "string", "description": "日志文件路径；默认临时目录"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
                },
                "required": ["alias", "command"],
            },
        },
        "handler": tool_remote_spawn,
    },
    "remote_tail": {
        "schema": {
            "name": "remote_tail",
            "description": "读取远端文件末尾若干行，用于轮询后台任务日志。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "path": {"type": "string", "description": "远端文件路径"},
                    "lines": {"type": "integer", "minimum": 1, "maximum": 5000, "description": "默认 50 行"},
                    "strip_ansi": {"type": "boolean", "description": "去掉终端控制序列，默认 false"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
                },
                "required": ["alias", "path"],
            },
        },
        "handler": tool_remote_tail,
    },
    "remote_kill": {
        "schema": {
            "name": "remote_kill",
            "description": "按进程号结束远端进程：Windows taskkill /T，Linux kill。force=true 用强杀。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "pid": {"type": "integer", "minimum": 1},
                    "force": {"type": "boolean", "description": "强杀，默认 false"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
                },
                "required": ["alias", "pid"],
            },
        },
        "handler": tool_remote_kill,
    },
    "remote_ports": {
        "schema": {
            "name": "remote_ports",
            "description": "列出远端正在监听的 TCP 端口。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
                },
                "required": ["alias"],
            },
        },
        "handler": tool_remote_ports,
    },
    "remote_wait": {
        "schema": {
            "name": "remote_wait",
            "description": "等进程退出，最多 timeout 秒；可顺带返回日志末尾。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "pid": {"type": "integer", "minimum": 1},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 570, "description": "默认 60 秒"},
                    "log": {"type": "string", "description": "日志路径，传入时返回末尾 lines 行"},
                    "lines": {"type": "integer", "minimum": 1, "maximum": 5000, "description": "默认 20 行"},
                },
                "required": ["alias", "pid"],
            },
        },
        "handler": tool_remote_wait,
    },
    "remote_service": {
        "schema": {
            "name": "remote_service",
            "description": "查看与操作系统服务：Linux systemctl，Windows Get-Service/Start-Service。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "action": {"type": "string", "enum": ["list", "status", "start", "stop", "restart"]},
                    "name": {"type": "string", "description": "服务名；list 可省略"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
                    "wait_port": {"type": "integer", "minimum": 1, "maximum": 65535,
                                  "description": "操作后等待该远端端口打开，如 25013"},
                    "wait_timeout": {"type": "integer", "minimum": 1, "maximum": 570,
                                     "description": "等端口超时秒数，默认 30"},
                },
                "required": ["alias", "action"],
            },
        },
        "handler": tool_remote_service,
    },
    "remote_schtask": {
        "schema": {
            "name": "remote_schtask",
            "description": "Windows 计划任务管理：list/query/create/run/delete/enable/disable。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "action": {"type": "string",
                               "enum": ["list", "query", "create", "run", "delete", "enable", "disable"]},
                    "name": {"type": "string", "description": "任务名；list 可省略"},
                    "command": {"type": "string", "description": "create 时的命令，经 cmd /c 执行"},
                    "trigger": {"type": "string", "enum": ["startup", "logon", "once"],
                                "description": "默认 startup"},
                    "start_time": {"type": "string", "description": "trigger=once 时必填，yyyy-MM-dd HH:mm"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
                },
                "required": ["alias", "action"],
            },
        },
        "handler": tool_remote_schtask,
    },
    "remote_tunnel_start": {
        "schema": {
            "name": "remote_tunnel_start",
            "description": "建立 SSH 本地端口转发并常驻，返回隧道 id；用于浏览器等访问远端内网端口。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "local_host": {"type": "string", "description": "本地监听地址，默认 127.0.0.1"},
                    "local_port": {"type": "integer", "minimum": 1, "maximum": 65535},
                    "remote_host": {"type": "string", "description": "远端目标地址，默认 127.0.0.1"},
                    "remote_port": {"type": "integer", "minimum": 1, "maximum": 65535},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 60,
                                "description": "等待隧道就绪秒数，默认 5"},
                },
                "required": ["alias", "local_port", "remote_port"],
            },
        },
        "handler": tool_remote_tunnel_start,
    },
    "remote_tunnel_list": {
        "schema": {
            "name": "remote_tunnel_list",
            "description": "列出当前存活的 SSH 隧道。",
            "inputSchema": {"type": "object", "properties": {}},
        },
        "handler": tool_remote_tunnel_list,
    },
    "remote_tunnel_stop": {
        "schema": {
            "name": "remote_tunnel_stop",
            "description": "关闭指定 SSH 隧道。",
            "inputSchema": {
                "type": "object",
                "properties": {"id": {"type": "string", "description": "隧道 id"}},
                "required": ["id"],
            },
        },
        "handler": tool_remote_tunnel_stop,
    },
}
