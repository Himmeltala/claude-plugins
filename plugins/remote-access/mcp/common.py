"""
 * @Description: 远程主机配置、参数校验、命令执行与端口探测
 * @Author: Himmeltala
 * @Date: 2026-12-01
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-01
 * @FilePath: /plugins/remote-access/mcp/common.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path.home() / ".config" / "claude-remote" / "hosts.json"
OUTPUT_LIMIT = 65536
DEFAULT_TIMEOUT = 30
MAX_TIMEOUT = 600
ENV_PATTERN = re.compile(r"^\$\{ENV:([A-Za-z_][A-Za-z0-9_]*)\}$")


class ToolError(Exception):
    pass


@dataclass
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int


def require_str(args: dict, key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"缺少参数 {key}，或不是非空字符串")
    return value


def opt_str(args: dict, key: str, default=None):
    value = args.get(key, default)
    if value is not None and not isinstance(value, str):
        raise ToolError(f"参数 {key} 必须是字符串")
    return value


def opt_int(args: dict, key: str, default: int, minimum=None, maximum=None) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(f"参数 {key} 必须是整数")
    if minimum is not None and value < minimum:
        raise ToolError(f"参数 {key} 不能小于 {minimum}")
    if maximum is not None and value > maximum:
        raise ToolError(f"参数 {key} 不能大于 {maximum}")
    return value


def opt_bool(args: dict, key: str, default: bool) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise ToolError(f"参数 {key} 必须是布尔值")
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
    hosts = data.get("hosts")
    if not isinstance(hosts, dict):
        raise ToolError(f"配置文件缺少 hosts 对象：{config_path}")
    return data


def resolve_host(name: str, config: dict) -> dict:
    hosts = config.get("hosts") or {}
    entry = hosts.get(name)
    if not isinstance(entry, dict):
        raise ToolError(f"未知主机别名：{name}")
    for field in ("host", "user"):
        if not isinstance(entry.get(field), str) or not entry[field].strip():
            raise ToolError(f"主机 {name} 缺少字段 {field}")
    result = dict(entry)
    result["alias"] = name
    return result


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


def truncate(text: str, limit: int = OUTPUT_LIMIT) -> str:
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[已截断，原始长度 {len(text)} 字符]"


def decode_output(data) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        # Windows cmd 默认按 GBK/GB18030 输出中文
        try:
            return data.decode("gb18030")
        except UnicodeDecodeError:
            return data.decode("utf-8", "replace")


def run_command(argv, timeout: int = DEFAULT_TIMEOUT, env=None) -> ExecResult:
    if not argv:
        raise ToolError("命令不能为空")
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    started = time.monotonic()
    try:
        completed = subprocess.run(
            list(argv),
            capture_output=True,
            timeout=timeout,
            env=merged_env,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        duration = int((time.monotonic() - started) * 1000)
        output = decode_output(exc.stdout) + decode_output(exc.stderr)
        raise ToolError(f"命令超时（{timeout} 秒）：{truncate(output)}") from exc
    except FileNotFoundError as exc:
        raise ToolError(f"命令不存在：{argv[0]}") from exc
    duration = int((time.monotonic() - started) * 1000)
    return ExecResult(
        exit_code=completed.returncode,
        stdout=truncate(decode_output(completed.stdout)),
        stderr=truncate(decode_output(completed.stderr)),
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
