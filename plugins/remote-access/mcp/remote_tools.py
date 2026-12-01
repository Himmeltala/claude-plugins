"""
 * @Description: 远程主机工具：SSH 命令、SCP/SMB 文件、端口探测
 * @Author: Himmeltala
 * @Date: 2026-12-01
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-01
 * @FilePath: /plugins/remote-access/mcp/remote_tools.py
"""
from __future__ import annotations

import base64
import os
import re
import shutil
import tempfile
from pathlib import Path

import common
from common import ToolError

DEFAULT_PORTS = [22, 445, 3389, 5985]
DRIVE_PATTERN = re.compile(r"^([A-Za-z]):[\\/](.*)$")
UNC_PATTERN = re.compile(r"^//([^/]+)/([^/]+)(?:/(.*))?$")


def _auth_prefix(host_cfg: dict):
    argv = []
    env = {}
    key_path = host_cfg.get("key_path")
    password = host_cfg.get("password")
    if key_path:
        return argv, env
    if not password:
        raise ToolError("主机未配置 password 或 key_path，无法非交互登录")
    if not shutil.which("sshpass"):
        raise ToolError("缺少 sshpass，无法用密码登录")
    argv.extend(["sshpass", "-e"])
    env["SSHPASS"] = common.secret_value(password)
    return argv, env


def _common_opts(host_cfg: dict):
    strict = host_cfg.get("strict_host_key")
    check = "yes" if strict else "accept-new"
    opts = [
        "-o", f"StrictHostKeyChecking={check}",
        "-o", "ConnectTimeout=10",
    ]
    key_path = host_cfg.get("key_path")
    if key_path:
        opts.extend(["-i", str(Path(key_path).expanduser()), "-o", "BatchMode=yes"])
    elif not host_cfg.get("password"):
        opts.extend(["-o", "BatchMode=yes"])
    return opts


def _target(host_cfg: dict) -> str:
    return f"{host_cfg['user']}@{host_cfg['host']}"


def _port(host_cfg: dict) -> str:
    return str(int(host_cfg.get("port") or 22))


def build_ssh_exec(host_cfg: dict, command: str, shell: str = None):
    auth, env = _auth_prefix(host_cfg)
    argv = auth + ["ssh"] + _common_opts(host_cfg) + ["-p", _port(host_cfg), _target(host_cfg)]
    selected_shell = (shell or host_cfg.get("shell") or "cmd").lower()
    if host_cfg.get("os") == "windows" and selected_shell == "powershell":
        encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
        argv.append(f"powershell -NoProfile -EncodedCommand {encoded}")
    else:
        argv.append(command)
    return argv, env


def build_scp(host_cfg: dict, local: str, remote: str, direction: str, recursive: bool = False):
    auth, env = _auth_prefix(host_cfg)
    argv = auth + ["scp"] + _common_opts(host_cfg) + ["-P", _port(host_cfg)]
    if recursive:
        argv.append("-r")
    if host_cfg.get("os") == "windows":
        remote = remote.replace("\\", "/")
    if direction == "upload":
        argv.extend([local, f"{_target(host_cfg)}:{remote}"])
    elif direction == "download":
        argv.extend([f"{_target(host_cfg)}:{remote}", local])
    else:
        raise ToolError(f"未知传输方向：{direction}")
    return argv, env


def parse_smb_path(default_share: str, remote_path: str):
    path = (remote_path or "").strip()
    if not path:
        raise ToolError("缺少远端路径")
    drive = DRIVE_PATTERN.match(path)
    if drive:
        return f"{drive.group(1).upper()}$", drive.group(2).replace("\\", "/")
    unc = UNC_PATTERN.match(path)
    if unc:
        return unc.group(2), (unc.group(3) or "").replace("\\", "/")
    if not default_share:
        raise ToolError("未配置 smb_share，无法确定 SMB 共享")
    return default_share, path.replace("\\", "/").lstrip("/")


def build_smb_command(host_cfg: dict, share: str, action: str, local: str = None, remote: str = None):
    if action == "upload":
        script = f'put "{local}" "{remote}"'
    elif action == "download":
        script = f'get "{remote}" "{local}"'
    elif action == "list":
        script = f'ls "{remote or "."}"'
    else:
        raise ToolError(f"未知 SMB 操作：{action}")
    argv = ["smbclient", f"//{host_cfg['host']}/{share}", "-c", script]
    return argv, script


def _smb_auth_file(host_cfg: dict) -> str:
    password = common.secret_value(host_cfg.get("password"))
    handle, path = tempfile.mkstemp(prefix="remote-access-smb-", suffix=".conf")
    os.chmod(path, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(f"username = {host_cfg['user']}\n")
        stream.write(f"password = {password}\n")
        if host_cfg.get("domain"):
            stream.write(f"domain = {host_cfg['domain']}\n")
    return path


def _run_smb(host_cfg: dict, share: str, action: str, local: str = None, remote: str = None, timeout: int = 30):
    if not shutil.which("smbclient"):
        raise ToolError("缺少 smbclient，无法使用 SMB")
    auth_path = _smb_auth_file(host_cfg)
    try:
        argv, _ = build_smb_command(host_cfg, share, action, local=local, remote=remote)
        argv = [argv[0], "-A", auth_path] + argv[1:]
        return common.run_command(argv, timeout=timeout)
    finally:
        try:
            os.unlink(auth_path)
        except OSError:
            pass


def _config_and_host(args: dict):
    config = common.load_config()
    alias = common.require_str(args, "alias")
    return config, common.resolve_host(alias, config)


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
        host_cfg = common.resolve_host(common.require_str(args, "alias"), config)
        host = host_cfg["host"]
    else:
        host = common.require_str(args, "host")
    ports = _parse_ports(args.get("ports"))
    results = [{"port": port, "state": common.port_state(host, port)} for port in ports]
    return {"host": host, "ports": results}


def tool_remote_exec(args: dict):
    _, host_cfg = _config_and_host(args)
    if host_cfg.get("os") == "windows" and host_cfg.get("transport") == "smb":
        raise ToolError("Windows 主机未开启 OpenSSH，请先在桌面启用 sshd 并放行 22 端口")
    command = common.require_str(args, "command")
    shell = common.opt_str(args, "shell")
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    argv, env = build_ssh_exec(host_cfg, command, shell)
    result = common.run_command(argv, timeout=timeout, env=env)
    data = {
        "alias": host_cfg["alias"],
        "exitCode": result.exit_code,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "durationMs": result.duration_ms,
    }
    if result.exit_code == 255:
        if host_cfg.get("os") == "windows":
            data["hint"] = "Windows 主机未开启或无法连接 OpenSSH，请启用 sshd 并放行 22 端口"
        else:
            data["hint"] = "SSH 连接失败，确认 22 端口、SSH 服务与账号密码"
    return data


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def tool_remote_upload(args: dict):
    _, host_cfg = _config_and_host(args)
    local = Path(common.require_str(args, "local")).expanduser().resolve()
    if not local.exists():
        raise ToolError(f"本地路径不存在：{local}")
    remote = common.require_str(args, "remote")
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    transport = host_cfg.get("transport", "auto")
    if transport != "smb":
        argv, env = build_scp(host_cfg, str(local), remote, "upload", recursive=local.is_dir())
        result = common.run_command(argv, timeout=timeout, env=env)
        if result.exit_code == 0:
            return {
                "alias": host_cfg["alias"], "transport": "ssh", "local": str(local),
                "remote": remote, "bytes": _size(local),
            }
        if not (host_cfg.get("os") == "windows" and host_cfg.get("smb_share")):
            raise ToolError(f"SCP 上传失败：{result.stderr or result.stdout}")
    if local.is_dir():
        raise ToolError("SMB 上传不支持目录，请打包为文件或改用 SSH")
    share, remote_rel = parse_smb_path(host_cfg.get("smb_share"), remote)
    result = _run_smb(host_cfg, share, "upload", local=str(local), remote=remote_rel, timeout=timeout)
    if result.exit_code != 0:
        raise ToolError(f"SMB 上传失败：{result.stderr or result.stdout}")
    return {
        "alias": host_cfg["alias"], "transport": "smb", "share": share,
        "local": str(local), "remote": remote_rel, "bytes": local.stat().st_size,
    }


def tool_remote_download(args: dict):
    _, host_cfg = _config_and_host(args)
    remote = common.require_str(args, "remote")
    local = Path(common.require_str(args, "local")).expanduser().resolve()
    if local.is_dir():
        raise ToolError(f"本地路径是目录，请指定文件名：{local}")
    overwrite = common.opt_bool(args, "overwrite", False)
    if local.exists() and not overwrite:
        raise ToolError(f"本地文件已存在：{local}；需要覆盖请传 overwrite=true")
    local.parent.mkdir(parents=True, exist_ok=True)
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    temp = local.parent / f".{local.name}.remote-tmp{os.getpid()}"
    transport = host_cfg.get("transport", "auto")
    try:
        if transport != "smb":
            argv, env = build_scp(host_cfg, str(temp), remote, "download")
            result = common.run_command(argv, timeout=timeout, env=env)
            if result.exit_code == 0 and temp.exists():
                os.replace(temp, local)
                return {
                    "alias": host_cfg["alias"], "transport": "ssh", "remote": remote,
                    "local": str(local), "bytes": local.stat().st_size,
                    "sha256": common.sha256_file(local),
                }
            if not (host_cfg.get("os") == "windows" and host_cfg.get("smb_share")):
                raise ToolError(f"SCP 下载失败：{result.stderr or result.stdout}")
        share, remote_rel = parse_smb_path(host_cfg.get("smb_share"), remote)
        result = _run_smb(host_cfg, share, "download", local=str(temp), remote=remote_rel, timeout=timeout)
        if result.exit_code != 0 or not temp.exists():
            raise ToolError(f"SMB 下载失败：{result.stderr or result.stdout}")
        os.replace(temp, local)
        return {
            "alias": host_cfg["alias"], "transport": "smb", "share": share,
            "remote": remote_rel, "local": str(local), "bytes": local.stat().st_size,
            "sha256": common.sha256_file(local),
        }
    finally:
        if temp.exists():
            temp.unlink()


def tool_remote_list(args: dict):
    _, host_cfg = _config_and_host(args)
    path = common.opt_str(args, "path", ".") or "."
    timeout = common.opt_int(args, "timeout", common.DEFAULT_TIMEOUT, 1, common.MAX_TIMEOUT)
    transport = host_cfg.get("transport", "auto")
    if host_cfg.get("os") == "windows" and transport == "smb":
        share, remote_rel = parse_smb_path(host_cfg.get("smb_share"), path)
        result = _run_smb(host_cfg, share, "list", remote=remote_rel, timeout=timeout)
        return {
            "alias": host_cfg["alias"], "transport": "smb", "share": share,
            "path": remote_rel, "exitCode": result.exit_code,
            "output": result.stdout or result.stderr,
        }
    command = f'dir "{path}"' if host_cfg.get("os") == "windows" else f'ls -la -- "{path}"'
    argv, env = build_ssh_exec(host_cfg, command)
    result = common.run_command(argv, timeout=timeout, env=env)
    if result.exit_code == 255 and host_cfg.get("os") == "windows" and host_cfg.get("smb_share") and transport == "auto":
        share, remote_rel = parse_smb_path(host_cfg.get("smb_share"), path)
        smb_result = _run_smb(host_cfg, share, "list", remote=remote_rel, timeout=timeout)
        return {
            "alias": host_cfg["alias"], "transport": "smb", "share": share,
            "path": remote_rel, "exitCode": smb_result.exit_code,
            "output": smb_result.stdout or smb_result.stderr,
        }
    return {
        "alias": host_cfg["alias"], "transport": "ssh", "path": path,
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
            "description": "上传文件：优先 SCP，Windows 未开 SSH 时回退 SMB。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "alias": {"type": "string"},
                    "local": {"type": "string", "description": "本地文件或目录"},
                    "remote": {"type": "string", "description": "远端路径，Windows 可写 C:\\path\\file"},
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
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
                    "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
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
