# @Author: Himmeltala
# @Date: 2026-12-01 11:56:58
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\remote-access\mcp\common.py
# @Description: 远程主机配置、参数校验、命令执行与端口探测

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import signal
import socket
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path.home() / ".config" / "claude-remote" / "hosts.json"
OUTPUT_LIMIT = 65536
DEFAULT_TIMEOUT = 30
DEFAULT_TRANSFER_TIMEOUT = 300
MAX_TIMEOUT = 600
# 传输单独放宽：设备网络差时百兆级安装包可能超过 10 分钟
MAX_TRANSFER_TIMEOUT = 3600
ENV_PATTERN = re.compile(r"^\$\{ENV:([A-Za-z_][A-Za-z0-9_]*)\}$")
ANSI_PATTERN = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class ToolError(Exception):
    pass


class ParamError(ToolError):
    # 参数校验失败；MCP 规范把 Invalid arguments 列为协议错误，server 按 -32602 返回
    pass


@dataclass
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int


@dataclass(frozen=True)
class HostConfig:
    alias: str
    host: str
    user: str
    port: int = 22
    os: str = "linux"
    transport: str = "auto"
    shell: str = "cmd"
    smb_share: str = ""
    output_encoding: str | None = None
    utf8_output: bool = False
    strict_host_key: bool = False
    key_path: str | None = None
    password: str | None = None
    domain: str | None = None

    @classmethod
    def from_entry(cls, alias: str, entry: dict) -> "HostConfig":
        for field in ("host", "user"):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                raise ToolError(f"主机 {alias} 缺少字段 {field}")
        return cls(
            alias=alias,
            host=entry["host"],
            user=entry["user"],
            port=int(entry.get("port") or 22),
            os=str(entry.get("os") or "linux").lower(),
            transport=str(entry.get("transport") or "auto").lower(),
            shell=str(entry.get("shell") or "cmd").lower(),
            smb_share=str(entry.get("smb_share") or ""),
            output_encoding=entry.get("output_encoding"),
            utf8_output=bool(entry.get("utf8_output")),
            strict_host_key=bool(entry.get("strict_host_key")),
            key_path=entry.get("key_path"),
            password=entry.get("password"),
            domain=entry.get("domain"),
        )

    @property
    def is_windows(self) -> bool:
        return self.os == "windows"

    @property
    def smb_for_files(self) -> bool:
        return self.transport == "smb"

    def can_exec(self) -> bool:
        return not (self.is_windows and self.transport == "smb")

    def can_fallback_to_smb(self) -> bool:
        return self.transport == "auto" and self.is_windows and bool(self.smb_share)


def require_str(args: dict, key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ParamError(f"缺少参数 {key}，或不是非空字符串")
    return value


def opt_str(args: dict, key: str, default=None):
    value = args.get(key, default)
    if value is not None and not isinstance(value, str):
        raise ParamError(f"参数 {key} 必须是字符串")
    return value


def opt_int(args: dict, key: str, default: int, minimum=None, maximum=None) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ParamError(f"参数 {key} 必须是整数")
    if minimum is not None and value < minimum:
        raise ParamError(f"参数 {key} 不能小于 {minimum}")
    if maximum is not None and value > maximum:
        raise ParamError(f"参数 {key} 不能大于 {maximum}")
    return value


def opt_bool(args: dict, key: str, default: bool) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise ParamError(f"参数 {key} 必须是布尔值")
    return value


def config_path(path=None) -> Path:
    if path:
        return Path(path).expanduser()
    env_path = os.environ.get("REMOTE_ACCESS_CONFIG")
    return Path(env_path).expanduser() if env_path else DEFAULT_CONFIG


def load_config(path=None) -> dict:
    file_path = config_path(path)
    if not file_path.exists():
        return {"hosts": {}}
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ToolError(f"配置文件读取失败：{file_path}：{exc}") from exc
    hosts = data.get("hosts")
    if not isinstance(hosts, dict):
        raise ToolError(f"配置文件缺少 hosts 对象：{file_path}")
    return data


def resolve_host(name: str, config: dict) -> HostConfig:
    hosts = config.get("hosts") or {}
    entry = hosts.get(name)
    if not isinstance(entry, dict):
        raise ToolError(f"未知主机别名：{name}")
    return HostConfig.from_entry(name, entry)


def secret_value(value, field: str = "password") -> str:
    if not isinstance(value, str):
        raise ToolError(f"字段 {field} 必须是字符串")
    match = ENV_PATTERN.match(value.strip())
    if not match:
        return value
    env_name = match.group(1)
    env_value = os.environ.get(env_name)
    if not env_value:
        raise ToolError(f"环境变量 {env_name} 未设置，无法读取字段 {field}")
    return env_value


def truncate(text, limit: int = OUTPUT_LIMIT) -> str:
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[已截断，原始长度 {len(text)} 字符]"


def strip_ansi(text) -> str:
    """去掉终端控制序列，CLI 进度条、光标控制会塞满输出。"""
    if not text:
        return text or ""
    return ANSI_PATTERN.sub("", text)


CLIXML_MARK = "#< CLIXML"
CLIXML_ESCAPE = re.compile(r"_x([0-9A-Fa-f]{4})_")


def _unescape_clixml_text(text: str) -> str:
    text = html.unescape(text)
    return CLIXML_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text)


def clean_clixml(text) -> str:
    """PowerShell 非交互输出的 stderr 带 CLIXML 包装，解析出其中的文本。"""
    if not text:
        return text or ""
    start = text.find(CLIXML_MARK)
    if start < 0:
        return text
    body = text[start + len(CLIXML_MARK):].strip()
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return _unescape_clixml_text(body)
    parts = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "S" and node.text:
            parts.append(node.text)
    return _unescape_clixml_text("".join(parts)) if parts else ""


def _try_decode(data, encoding):
    if not encoding:
        return None
    try:
        return data.decode(encoding)
    except (UnicodeDecodeError, LookupError):
        return None


def decode_output(data, preferred: str | None = None) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    for encoding in (preferred, "utf-8"):
        text = _try_decode(data, encoding)
        if text is not None:
            return text
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = _try_decode(data, "utf-16")
        if text is not None:
            return text
    if b"\x00" in data:
        for encoding in ("utf-16-le", "utf-16-be"):
            text = _try_decode(data, encoding)
            if text is not None:
                return text
    # Windows cmd 默认按 GBK/GB18030 输出中文
    text = _try_decode(data, "gb18030")
    if text is not None:
        return text
    return data.decode("utf-8", "replace")


def _kill_process_group(proc) -> None:
    # 超时只杀直接子进程会让 sshpass 下的 ssh 残留，整个进程组一起杀
    if hasattr(os, "killpg"):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
            return
        except (ProcessLookupError, PermissionError):
            pass
    try:
        proc.kill()
    except ProcessLookupError:
        pass


def run_command(argv, timeout: int = DEFAULT_TIMEOUT, env=None, output_encoding: str | None = None) -> ExecResult:
    if not argv:
        raise ToolError("命令不能为空")
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            list(argv),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            env=merged_env,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        raise ToolError(f"命令不存在：{argv[0]}") from exc
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_process_group(proc)
        stdout, stderr = proc.communicate()
        if not stdout and not stderr:
            stdout, stderr = exc.stdout, exc.stderr
        duration = int((time.monotonic() - started) * 1000)
        output = decode_output(stdout, output_encoding) + decode_output(stderr, output_encoding)
        raise ToolError(f"命令超时（{timeout} 秒）：{truncate(output)}") from exc
    duration = int((time.monotonic() - started) * 1000)
    return ExecResult(
        exit_code=proc.returncode,
        stdout=truncate(decode_output(stdout, output_encoding)),
        stderr=truncate(decode_output(stderr, output_encoding)),
        duration_ms=duration,
    )


def port_state(host: str, port: int, timeout: float = 2.0) -> str:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return "open"
    except (ConnectionRefusedError, socket.gaierror):
        return "closed"
    except socket.timeout:
        return "timeout"
    except OSError:
        return "timeout"


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
