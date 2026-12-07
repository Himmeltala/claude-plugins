# @Author: Himmeltala
# @Date: 2026-12-02 13:27:21
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\tests\support.py
# @Description: 测试公共常量与 CLI 调用辅助。

import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cli"))
LOG_PATH = Path(tempfile.mkdtemp(prefix="office-test-")) / "office.log"
os.environ["OFFICE_LOG"] = str(LOG_PATH)

CLI = ROOT / "cli" / "office.py"


def run_cli(*args: str, stdin: Optional[str] = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def cli_json(*args: str) -> dict:
    proc = run_cli(*args)
    if proc.returncode != 0:
        raise AssertionError(f"CLI 失败：{proc.stderr.strip()}")
    return json.loads(proc.stdout)


PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Zl1sAAAAASUVORK5CYII="
)
