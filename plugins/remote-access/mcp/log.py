# @Author: Himmeltala
# @Date: 2026-12-02 09:33:14
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\remote-access\mcp\log.py
# @Description: 工具调用日志：脱敏、轮转与惰性初始化

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_LIMIT = 5 * 1024 * 1024
SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|pwd|token|authorization|sshpass)"
    r"(\s*[=:]\s*)(bearer\s+)?(\"[^\"]*\"|'[^']*'|\S+)"
)

_LOGGER: logging.Logger | None = None


def log_path() -> Path:
    configured = os.environ.get("REMOTE_ACCESS_LOG")
    if configured:
        return Path(configured).expanduser()
    state_home = os.environ.get("XDG_STATE_HOME")
    base = Path(state_home).expanduser() if state_home else Path.home() / ".local" / "state"
    return base / "claude-remote" / "remote-access.log"


def redact(text) -> str:
    return SECRET_PATTERN.sub(
        lambda match: f"{match.group(1)}{match.group(2)}{match.group(3) or ''}***", str(text or "")
    )


class _SecureRotatingFileHandler(RotatingFileHandler):
    def doRollover(self):
        super().doRollover()
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass


def _build_logger() -> logging.Logger:
    logger = logging.getLogger("remote-access")
    level = logging.DEBUG if os.environ.get("REMOTE_ACCESS_LOG_LEVEL", "").lower() == "debug" else logging.INFO
    logger.setLevel(level)
    logger.propagate = False
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = _SecureRotatingFileHandler(path, maxBytes=LOG_LIMIT, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        try:
            os.chmod(path, 0o600)
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
    except OSError as exc:
        logger.addHandler(logging.NullHandler())
        sys.stderr.write(f"remote-access 日志文件不可写：{path}：{exc}\n")
    return logger


def get_logger() -> logging.Logger:
    global _LOGGER
    if _LOGGER is None:
        _LOGGER = _build_logger()
    return _LOGGER


def debug_enabled() -> bool:
    return get_logger().isEnabledFor(logging.DEBUG)


def log_event(payload: dict) -> None:
    payload["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    payload["pid"] = os.getpid()
    get_logger().info(json.dumps(payload, ensure_ascii=False))


def result_meta(data) -> dict:
    if not isinstance(data, dict):
        return {}
    return {key: data[key] for key in ("exitCode", "transport", "share", "bytes") if data.get(key) is not None}
