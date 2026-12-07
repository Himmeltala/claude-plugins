# @Author: Himmeltala
# @Date: 2026-12-02 09:33:14
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\remote-access\mcp\smb_transport.py
# @Description: SMB 传输：smbclient 文件上传下载、目录列表、路径映射与建目录

from __future__ import annotations

import os
import posixpath
import re
import shutil
import tempfile
from pathlib import Path

import common
from common import HostConfig, ToolError

DRIVE_PATTERN = re.compile(r"^([A-Za-z]):[\\/](.*)$")
UNC_PATTERN = re.compile(r"^//([^/]+)/([^/]+)(?:/(.*))?$")


def parse_smb_path(default_share, remote_path: str):
    path = (remote_path or "").strip()
    if not path:
        raise ToolError("缺少远端路径")
    unc = UNC_PATTERN.match(path)
    if unc:
        return unc.group(1), unc.group(2), (unc.group(3) or "").replace("\\", "/")
    drive = DRIVE_PATTERN.match(path)
    if drive:
        return None, f"{drive.group(1).upper()}$", drive.group(2).replace("\\", "/")
    if not default_share:
        raise ToolError("未配置 smb_share，无法确定 SMB 共享")
    return None, default_share, path.replace("\\", "/").lstrip("/")


def build_smb_script(action: str, local: str | None = None, remote: str | None = None) -> str:
    if action == "upload":
        return f'put "{local}" "{remote}"'
    if action == "download":
        return f'get "{remote}" "{local}"'
    if action == "list":
        return f'ls "{remote or "."}"'
    if action == "stat":
        return f'allinfo "{remote}"'
    raise ToolError(f"未知 SMB 操作：{action}")


class SmbTransport:
    def __init__(self, host: HostConfig):
        self.host = host

    def resolve(self, remote: str):
        unc_host, share, remote_rel = parse_smb_path(self.host.smb_share, remote)
        if unc_host and unc_host.lower() != self.host.host.lower():
            raise ToolError(f"UNC 路径主机 {unc_host} 与配置主机 {self.host.host} 不一致")
        return share, remote_rel

    def _auth_file(self) -> str:
        password = common.secret_value(self.host.password)
        handle, path = tempfile.mkstemp(prefix="remote-access-smb-", suffix=".conf")
        os.chmod(path, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(f"username = {self.host.user}\n")
            stream.write(f"password = {password}\n")
            if self.host.domain:
                stream.write(f"domain = {self.host.domain}\n")
        return path

    def _run(self, share: str, script: str, timeout: int):
        if not shutil.which("smbclient"):
            raise ToolError("缺少 smbclient，无法使用 SMB")
        auth_path = self._auth_file()
        try:
            argv = [
                "smbclient", f"//{self.host.host}/{share}", "-A", auth_path, "-c", script
            ]
            return common.run_command(
                argv, timeout=timeout, output_encoding=self.host.output_encoding
            )
        finally:
            try:
                os.unlink(auth_path)
            except OSError:
                pass

    def upload(self, local: Path, remote: str, timeout: int):
        share, remote_rel = self.resolve(remote)
        result = self._run(share, build_smb_script("upload", local=str(local), remote=remote_rel), timeout)
        return result, share, remote_rel

    def download(self, remote: str, local: Path, timeout: int):
        share, remote_rel = self.resolve(remote)
        result = self._run(share, build_smb_script("download", local=str(local), remote=remote_rel), timeout)
        return result, share, remote_rel

    def list(self, path: str, timeout: int):
        share, remote_rel = self.resolve(path)
        result = self._run(share, build_smb_script("list", remote=remote_rel), timeout)
        return result, share, remote_rel

    def join(self, remote: str, name: str) -> str:
        return f"{remote.rstrip('/')}/{name}"

    def kind(self, remote: str, timeout: int) -> str:
        share, remote_rel = self.resolve(remote)
        result = self._run(share, build_smb_script("stat", remote=remote_rel), timeout)
        text = (result.stdout or "") + (result.stderr or "")
        missing_markers = (
            "NT_STATUS_OBJECT_NAME_NOT_FOUND",
            "NT_STATUS_NO_SUCH_FILE",
            "NT_STATUS_OBJECT_PATH_NOT_FOUND",
        )
        if any(marker in text for marker in missing_markers):
            return "missing"
        if result.exit_code != 0:
            return "unknown"
        return "exists"

    def ensure_dirs(self, remote: str, timeout: int) -> None:
        share, remote_rel = self.resolve(remote)
        raw = remote_rel.rstrip("/")
        directory = raw if remote_rel.endswith("/") else posixpath.dirname(raw)
        parts = [item for item in directory.split("/") if item]
        if not parts:
            return
        script = "; ".join(f'mkdir "{"/".join(parts[:index + 1])}"' for index in range(len(parts)))
        result = self._run(share, script, timeout)
        text = (result.stdout or "") + (result.stderr or "")
        if result.exit_code != 0 and "NT_STATUS_OBJECT_NAME_COLLISION" not in text:
            raise ToolError(f"创建远端目录失败：{directory}：{text.strip()}")
