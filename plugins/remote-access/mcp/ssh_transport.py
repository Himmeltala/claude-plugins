# @Author: Himmeltala
# @Date: 2026-12-02 09:33:14
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\remote-access\mcp\ssh_transport.py
# @Description: SSH/SCP 传输：命令执行、文件传输、远端路径探测与建目录

from __future__ import annotations

import base64
import ntpath
import posixpath
import re
import shlex
import shutil
import time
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
        # 非交互 SSH 下 Write-Progress 会报控制台缓冲区错误，统一关掉进度条；
        # 输出编码固定 UTF-8，避免中文经默认代码页变成乱码
        wrapped = (
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
            "$OutputEncoding=[Text.Encoding]::UTF8; "
            f"$ProgressPreference='SilentlyContinue'; {command}"
        )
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
        result = common.run_command(
            argv, timeout=timeout, env=env, output_encoding=self.host.output_encoding
        )
        if self.host.is_windows:
            result.stdout = common.clean_clixml(result.stdout)
            result.stderr = common.clean_clixml(result.stderr)
        return result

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
            # Windows PowerShell 5.1 的 New-Item 没有 -LiteralPath 参数
            command = f"New-Item -ItemType Directory -Force -Path '{literal}' | Out-Null"
            argv, env = build_ssh_exec(self.host, command, "powershell")
        else:
            argv, env = build_ssh_exec(self.host, f"mkdir -p -- {shlex.quote(target)}")
        result = self._run(argv, env, timeout)
        if result.exit_code != 0:
            raise ToolError(f"创建远端目录失败：{target}：{result.stderr or result.stdout}")

    def _ps(self, script: str, timeout: int):
        argv, env = build_ssh_exec(self.host, script, "powershell")
        return self._run(argv, env, timeout)

    def spawn(self, command: str, log_path: str | None, timeout: int):
        """脱离当前会话启动命令，返回 pid 与日志路径；输出写到日志文件。"""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if self.host.is_windows:
            # Public 目录普通用户也可写，避免非管理员登录时日志创建失败
            out = log_path or f"C:\\Users\\Public\\remote-spawn-{stamp}.log"
            # Start-Process 起的进程会随 SSH 会话结束被杀，改用 WMI 创建，
            # 进程独立于会话，身份仍是登录用户
            command_line = f'cmd.exe /c {command} > "{out}" 2>&1'
            script = (
                f"$cmd = {_ps_lit(command_line)}; "
                "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
                "-Arguments @{ CommandLine = $cmd }; "
                "if ($r.ReturnValue -ne 0) { "
                "Write-Error ('Win32_Process.Create 返回 ' + $r.ReturnValue); exit 1 }; "
                "$r.ProcessId"
            )
            result = self._ps(script, timeout)
            paths = {"logPath": out, "errPath": out}
        else:
            out = log_path or f"/tmp/remote-spawn-{stamp}.log"
            wrapped = f"nohup sh -c {shlex.quote(command)} > {shlex.quote(out)} 2>&1 & echo $!"
            result = self.exec(wrapped, None, timeout)
            paths = {"logPath": out, "errPath": out}
        if result.exit_code != 0:
            raise ToolError(f"启动失败（退出码 {result.exit_code}）：{result.stderr or result.stdout}")
        tail = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        pid = None
        for line in reversed(tail):
            if line.isdigit():
                pid = int(line)
                break
        if pid is None:
            raise ToolError(f"未能取得进程号：{result.stdout or result.stderr}")
        return {"pid": pid, **paths}

    def kill(self, pid: int, force: bool, timeout: int):
        if self.host.is_windows:
            command = f"taskkill /PID {pid} /T /F"
            return self.exec(command, None, timeout)
        command = f"kill -{'KILL' if force else 'TERM'} {pid}"
        return self.exec(command, None, timeout)

    def tail(self, path: str, lines: int, timeout: int):
        if self.host.is_windows:
            script = f"Get-Content -LiteralPath {_ps_lit(path)} -Tail {lines} -ErrorAction SilentlyContinue"
            return self._ps(script, timeout)
        return self.exec(f"tail -n {lines} -- {shlex.quote(path)}", None, timeout)

    def ports(self, timeout: int):
        if self.host.is_windows:
            return self.exec("netstat -ano | findstr LISTENING", None, timeout)
        return self.exec("ss -ltnp 2>/dev/null || netstat -ltnp 2>/dev/null", None, timeout)

    def wait_port(self, port: int, seconds: int, timeout: int):
        """在远端本机等端口打开；控制端网络不可达或端口只监听回环时也能判断。"""
        if self.host.is_windows:
            script = (
                f"$end=(Get-Date).AddSeconds({seconds}); "
                "while((Get-Date) -lt $end){ "
                f"try{{ $c=New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1',{port}); "
                "$c.Close(); 'open'; exit 0 }catch{}; "
                "Start-Sleep -Milliseconds 500 }; 'timeout'; exit 1"
            )
            return self._ps(script, timeout)
        script = (
            f"end=$((SECONDS+{seconds})); "
            "while [ $SECONDS -lt $end ]; do "
            f"if (exec 3<>/dev/tcp/127.0.0.1/{port}) 2>/dev/null; then echo open; exit 0; fi; "
            "sleep 0.5; done; echo timeout; exit 1"
        )
        return self.exec(f"bash -c {shlex.quote(script)}", None, timeout)

    def wait(self, pid: int, seconds: int, timeout: int):
        """等进程退出，最多 seconds 秒；返回 exited 或 timeout。"""
        if self.host.is_windows:
            script = (
                f"$end = (Get-Date).AddSeconds({seconds}); "
                f"while ((Get-Process -Id {pid} -ErrorAction SilentlyContinue) -and ((Get-Date) -lt $end)) "
                "{ Start-Sleep -Milliseconds 500 }; "
                f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 'timeout' }} else {{ 'exited' }}"
            )
            return self._ps(script, timeout)
        command = (
            f"timeout {seconds} sh -c 'while kill -0 {pid} 2>/dev/null; do sleep 1; done'; "
            "[ $? -eq 124 ] && echo timeout || echo exited"
        )
        return self.exec(command, None, timeout)

    def sha256(self, path: str, timeout: int):
        """取远端文件 SHA256；文件不存在时输出为空。"""
        if self.host.is_windows:
            literal = _ps_lit(path)
            script = (
                f"if (Test-Path -LiteralPath {literal} -PathType Leaf) {{ "
                f"(Get-FileHash -Algorithm SHA256 -LiteralPath {literal}).Hash.ToLower() }}"
            )
            return self._ps(script, timeout)
        quoted = shlex.quote(path)
        return self.exec(f"if [ -f {quoted} ]; then sha256sum -- {quoted} | cut -d' ' -f1; fi", None, timeout)

    def service(self, action: str, name: str, timeout: int):
        if action != "list" and not name:
            raise ToolError("该动作需要 name")
        if self.host.is_windows:
            if action == "list":
                script = "Get-Service | Select-Object Status,Name,DisplayName | Format-Table -AutoSize | Out-String -Width 200"
            elif action == "status":
                script = f"Get-Service -Name {_ps_lit(name)} | Format-List Status,Name,DisplayName"
            elif action == "start":
                script = f"Start-Service -Name {_ps_lit(name)}; 'started'"
            elif action == "stop":
                script = f"Stop-Service -Name {_ps_lit(name)} -Force; 'stopped'"
            elif action == "restart":
                script = f"Restart-Service -Name {_ps_lit(name)} -Force; 'restarted'"
            else:
                raise ToolError(f"未知服务动作：{action}")
            return self._ps(script, timeout)
        if action == "list":
            command = "systemctl list-units --type=service --all --no-pager"
        elif action == "status":
            command = f"systemctl status {shlex.quote(name)} --no-pager -l"
        elif action in ("start", "stop", "restart"):
            command = f"systemctl {action} {shlex.quote(name)}"
        else:
            raise ToolError(f"未知服务动作：{action}")
        return self.exec(command, None, timeout)

    def schtask(self, action: str, name: str, command: str | None,
                trigger: str | None, start_time: str | None, timeout: int):
        if not self.host.is_windows:
            raise ToolError("remote_schtask 仅适用于 Windows；Linux 计划任务请用 remote_exec 拼 cron")
        if action != "list" and not name:
            raise ToolError("该动作需要 name")
        if action == "list":
            script = "Get-ScheduledTask | Select-Object TaskName,State | Format-Table -AutoSize | Out-String -Width 200"
        elif action == "query":
            script = f"Get-ScheduledTask -TaskName {_ps_lit(name)} | Format-List *"
        elif action == "create":
            if not command:
                raise ToolError("create 需要 command")
            action_cmd = (
                "New-ScheduledTaskAction -Execute 'cmd.exe' "
                f"-Argument {_ps_lit('/c ' + command)}"
            )
            if trigger in (None, "startup"):
                trigger_cmd = "New-ScheduledTaskTrigger -AtStartup"
            elif trigger == "logon":
                trigger_cmd = "New-ScheduledTaskTrigger -AtLogOn"
            elif trigger == "once":
                if not start_time:
                    raise ToolError("trigger=once 需要 start_time，格式 yyyy-MM-dd HH:mm")
                trigger_cmd = (
                    "New-ScheduledTaskTrigger -Once -At "
                    f"([datetime]::ParseExact({_ps_lit(start_time)},'yyyy-MM-dd HH:mm',"
                    "[Globalization.CultureInfo]::InvariantCulture))"
                )
            else:
                raise ToolError(f"未知触发方式：{trigger}")
            script = (
                f"$a = {action_cmd}; $t = {trigger_cmd}; "
                f"Register-ScheduledTask -TaskName {_ps_lit(name)} -Action $a -Trigger $t -Force | Out-Null; 'created'"
            )
        elif action == "run":
            script = f"Start-ScheduledTask -TaskName {_ps_lit(name)}; 'started'"
        elif action == "delete":
            script = f"Unregister-ScheduledTask -TaskName {_ps_lit(name)} -Confirm:$false; 'deleted'"
        elif action == "enable":
            script = f"Enable-ScheduledTask -TaskName {_ps_lit(name)} | Out-Null; 'enabled'"
        elif action == "disable":
            script = f"Disable-ScheduledTask -TaskName {_ps_lit(name)} | Out-Null; 'disabled'"
        else:
            raise ToolError(f"未知计划任务动作：{action}")
        return self._ps(script, timeout)


def _ps_lit(value: str) -> str:
    """PowerShell 单引号字符串字面量。"""
    return "'" + value.replace("'", "''") + "'"
