"""
 * @Description: SSH/SCP 传输：命令执行、文件传输、远端路径探测与建目录
 * @Author: Himmeltala
 * @Date: 2026-12-02
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-02
 * @FilePath: /plugins/remote-access/mcp/ssh_transport.py
"""
from __future__ import annotations

import base64
import ntpath
import posixpath
import re
import shlex
import shutil
from pathlib import Path

import common
from common import HostConfig, ToolError


def _auth_prefix(host: HostConfig):
    if host.key_path:
        return [], {}
    if not host.password:
        raise ToolError("主机未配置 password 或 key_path，无法非交互登录")
    if not shutil.which("sshpass"):
        raise ToolError("缺少 sshpass，无法用密码登录")
    return ["sshpass", "-e"], {"SSHPASS": common.secret_value(host.password)}


def _common_opts(host: HostConfig):
    check = "yes" if host.strict_host_key else "accept-new"
    opts = [
        "-o", f"StrictHostKeyChecking={check}",
        "-o", "ConnectTimeout=10",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=3",
    ]
    if host.key_path:
        opts.extend(["-i", str(Path(host.key_path).expanduser()), "-o", "BatchMode=yes"])
    elif not host.password:
        opts.extend(["-o", "BatchMode=yes"])
    return opts


def _target(host: HostConfig) -> str:
    return f"{host.user}@{host.host}"


def _port(host: HostConfig) -> str:
    return str(host.port)


def build_ssh_exec(host: HostConfig, command: str, shell: str | None = None):
    auth, env = _auth_prefix(host)
    argv = auth + ["ssh"] + _common_opts(host) + ["-p", _port(host), _target(host)]
    selected_shell = (shell or host.shell or "cmd").lower()
    if host.is_windows and selected_shell == "powershell":
        # 非交互 SSH 下 Write-Progress 会报控制台缓冲区错误，统一关掉进度条
        wrapped = f"$ProgressPreference='SilentlyContinue'; {command}"
        encoded = base64.b64encode(wrapped.encode("utf-16-le")).decode("ascii")
        argv.append(f"powershell -NoProfile -EncodedCommand {encoded}")
    else:
        if host.is_windows and host.utf8_output:
            command = "chcp 65001>nul & " + command
        argv.append(command)
    return argv, env


def build_scp(host: HostConfig, local: str, remote: str, direction: str, recursive: bool = False):
    auth, env = _auth_prefix(host)
    argv = auth + ["scp"] + _common_opts(host) + ["-P", _port(host)]
    if recursive:
        argv.append("-r")
    if host.is_windows:
        remote = remote.replace("\\", "/")
    if direction == "upload":
        argv.extend([local, f"{_target(host)}:{remote}"])
    elif direction == "download":
        argv.extend([f"{_target(host)}:{remote}", local])
    else:
        raise ToolError(f"未知传输方向：{direction}")
    return argv, env


def _join_remote(remote: str, name: str) -> str:
    if remote.endswith(("/", "\\")):
        return remote + name
    sep = "\\" if "\\" in remote and "/" not in remote else "/"
    return f"{remote}{sep}{name}"


def _target_dir(remote: str, windows: bool) -> str:
    path_module = ntpath if windows else posixpath
    raw = remote.rstrip("/\\")
    if remote.endswith(("/", "\\")):
        return raw
    parent = path_module.dirname(raw)
    if not parent or parent in ("/", "\\"):
        return ""
    if windows and re.fullmatch(r"[A-Za-z]:[\\/]?", parent):
        return ""
    return parent


class SshTransport:
    def __init__(self, host: HostConfig):
        self.host = host

    def _run(self, argv, env, timeout: int):
        return common.run_command(
            argv, timeout=timeout, env=env, output_encoding=self.host.output_encoding
        )

    def exec(self, command: str, shell: str | None, timeout: int):
        argv, env = build_ssh_exec(self.host, command, shell)
        return self._run(argv, env, timeout)

    def upload(self, local: Path, remote: str, recursive: bool, timeout: int):
        argv, env = build_scp(self.host, str(local), remote, "upload", recursive=recursive)
        return self._run(argv, env, timeout)

    def download(self, remote: str, local: Path, timeout: int):
        argv, env = build_scp(self.host, str(local), remote, "download")
        return self._run(argv, env, timeout)

    def list(self, path: str, timeout: int):
        command = f'dir "{path}"' if self.host.is_windows else f'ls -la -- "{path}"'
        return self.exec(command, None, timeout)

    def join(self, remote: str, name: str) -> str:
        return _join_remote(remote, name)

    def kind(self, remote: str, timeout: int) -> str:
        if self.host.is_windows:
            # 走 PowerShell 编码命令，避免中文路径经 cmd 代码页传过去变乱码
            path = remote.replace("/", "\\").rstrip("\\").replace("'", "''")
            command = (
                f"if (Test-Path -LiteralPath '{path}' -PathType Container) {{ exit 2 }} "
                f"elseif (Test-Path -LiteralPath '{path}') {{ exit 0 }} else {{ exit 1 }}"
            )
            argv, env = build_ssh_exec(self.host, command, "powershell")
        else:
            quoted = shlex.quote(remote)
            command = (
                f"if [ -d {quoted} ]; then exit 2; elif [ -e {quoted} ]; then exit 0; "
                f"else exit 1; fi"
            )
            argv, env = build_ssh_exec(self.host, command)
        result = self._run(argv, env, timeout)
        if result.exit_code == 0:
            return "file"
        if result.exit_code == 2:
            return "dir"
        if result.exit_code == 1:
            return "missing"
        return "unknown"

    def ensure_dirs(self, remote: str, timeout: int) -> None:
        target = _target_dir(remote, self.host.is_windows)
        if not target:
            return
        if self.host.is_windows:
            literal = target.replace("'", "''")
            command = f"New-Item -ItemType Directory -Force -LiteralPath '{literal}' | Out-Null"
            argv, env = build_ssh_exec(self.host, command, "powershell")
        else:
            argv, env = build_ssh_exec(self.host, f"mkdir -p -- {shlex.quote(target)}")
        result = self._run(argv, env, timeout)
        if result.exit_code != 0:
            raise ToolError(f"创建远端目录失败：{target}：{result.stderr or result.stdout}")
