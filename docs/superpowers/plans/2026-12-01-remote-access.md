# remote-access Plugin Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增 `remote-access` 插件，用固定 MCP 工具完成 Linux/Windows 的 SSH 命令执行、文件上传下载、SMB 文件兜底和 RDP 端口探测。

**Architecture:** MCP 服务用 Python 标准库手写 JSON-RPC，业务层调用系统 `ssh`、`sshpass`、`scp`、`smbclient`。主机配置读取 `~/.config/claude-remote/hosts.json`；工具层校验参数、屏蔽密码、统一超时与输出截断。

**Tech Stack:** Python 3.9+、Claude Code 插件清单、JSON-RPC over stdio、OpenSSH 客户端、Samba `smbclient`。

**Spec:** `~/docs/claude-plugins/2026-12-01/远程访问插件设计.md`

## Global Constraints

- 不依赖第三方 Python 包，只用标准库。
- 密码通过 `SSHPASS` 环境变量传给 `sshpass`，SMB 通过临时 `-A` 凭据文件，不把密码放进 argv。
- `remote_hosts` 与工具输出不得包含密码。
- 下载默认拒绝覆盖本地文件，`overwrite=true` 才覆盖。
- 命令默认超时 30 秒，最大 600 秒；stdout/stderr 截断到 65536 字符。
- Windows 未开 SSH 时，命令工具报错并提示开启步骤；文件可按配置回退 SMB。
- 不实现 WinRM、RDP 图形自动化、端口转发。

## Review Focus

- 密码为 `${ENV:VAR}` 但变量未设置：报明确错误，不回退成空密码。
- Windows 路径 `C:\a\b.txt` 与共享相对路径的 SMB 映射：不能把反斜杠原样塞进 `smbclient -c`。
- 远端命令含引号、空格、中文：SSH 只传一个远端命令串，不能本地拆分导致语义变化。
- 本地下载目标已存在：默认拒绝，不能静默覆盖。
- `remote_exec` 超时：必须杀进程并返回明确超时，不能挂住 MCP 进程。

---

### Task 1: 配置与公共执行层

**Files:**
- Create: `plugins/remote-access/mcp/common.py`
- Create: `plugins/remote-access/tests/test_remote_tools.py`

**Interfaces:**
- Produces: `ToolError`、`load_config(path=None) -> dict`、`resolve_host(name, config) -> dict`、`secret_value(value) -> str`、`run_command(argv, timeout, env=None) -> ExecResult`、`truncate(text, limit=65536) -> str`、`port_state(host, port, timeout=2.0) -> str`、`sha256_file(path) -> str`。
- `ExecResult` 字段：`exit_code: int`、`stdout: str`、`stderr: str`、`duration_ms: int`。

- [ ] **Step 1: Write failing tests** for config loading (plain password, `${ENV:VAR}`, missing env, missing host), `truncate`, and `run_command` exit code via `python3 -c`.
- [ ] **Step 2: Run** `python3 -m unittest plugins/remote-access/tests/test_remote_tools.py -v`; expect import failure.
- [ ] **Step 3: Implement** `common.py` with stdlib only; config default path `~/.config/claude-remote/hosts.json`; secret supports `${ENV:VAR}`; `run_command` uses `subprocess.run`, captures text, computes duration, kills on timeout.
- [ ] **Step 4: Run tests**; expect PASS.
- [ ] **Step 5: Commit** `feat(remote-access): 配置与执行层`.

### Task 2: SSH 命令与文件传输

**Files:**
- Create: `plugins/remote-access/mcp/remote_tools.py`
- Test: `plugins/remote-access/tests/test_remote_tools.py`

**Interfaces:**
- Consumes: Task 1 public functions.
- Produces: `build_ssh_exec(host_cfg, command, shell) -> tuple[list[str], dict]`、`build_scp(host_cfg, local, remote, direction, recursive) -> tuple[list[str], dict]`、`tool_remote_exec(args) -> dict`、`tool_remote_upload(args) -> dict`、`tool_remote_download(args) -> dict`。
- `build_ssh_exec` 返回 `(argv, env)`；Linux 原样命令；Windows `shell="powershell"` 包装为 `powershell -NoProfile -Command "<escaped>"`。

- [ ] **Step 1: Write failing tests** asserting SSH argv for Linux and Windows, `SSHPASS` env, key auth omission of `sshpass`, scp up/down argv, PowerShell quoting.
- [ ] **Step 2: Run tests**; expect failures.
- [ ] **Step 3: Implement** builders and tool handlers; `remote_exec` rejects Windows without SSH with message `Windows 主机未开启 OpenSSH，请先在桌面启用 sshd 并放行 22 端口`。
- [ ] **Step 4: Run tests**; expect PASS.
- [ ] **Step 5: Commit** `feat(remote-access): SSH 命令与文件传输`.

### Task 3: SMB 文件与目录列表

**Files:**
- Modify: `plugins/remote-access/mcp/remote_tools.py`
- Test: `plugins/remote-access/tests/test_remote_tools.py`

**Interfaces:**
- Produces: `parse_smb_path(default_share, remote_path) -> tuple[str, str]`、`build_smb_command(host_cfg, action, local=None, remote=None) -> tuple[list[str], str]`。
- SMB 凭据走临时文件，`smbclient -A <file> //host/share -c '<command>'`。

- [ ] **Step 1: Write failing tests** for `C:\Users\a.txt -> ("C$", "Users/a.txt")`, `D:\x\y -> ("D$", "x/y")`, configured share fallback, upload/download/list `-c` strings.
- [ ] **Step 2: Run tests**; expect failures.
- [ ] **Step 3: Implement** path mapping and SMB actions; `remote_list` returns raw `ls` output for both SSH and SMB.
- [ ] **Step 4: Run tests**; expect PASS.
- [ ] **Step 5: Commit** `feat(remote-access): SMB 文件与列表`.

### Task 4: 端口探测、主机列表与 MCP 协议

**Files:**
- Create: `plugins/remote-access/mcp/server.py`
- Modify: `plugins/remote-access/mcp/remote_tools.py`
- Create: `plugins/remote-access/.mcp.json`
- Create: `plugins/remote-access/.claude-plugin/plugin.json`

**Interfaces:**
- Produces: `remote_hosts`、`remote_probe` tool handlers; `TOOLS` registry consumed by `server.py`; MCP server name `remote`。

- [ ] **Step 1: Write failing protocol tests** for `initialize`, `tools/list`, unknown tool, `remote_hosts` no password, `remote_probe` default ports.
- [ ] **Step 2: Run tests**; expect failures.
- [ ] **Step 3: Implement** raw JSON-RPC loop copied from office pattern; probe ports `[22,445,3389,5985]`.
- [ ] **Step 4: Run tests**; expect PASS.
- [ ] **Step 5: Commit** `feat(remote-access): MCP 协议与探测`.

### Task 5: Skill、文档与市场注册

**Files:**
- Create: `plugins/remote-access/skills/remote-access/SKILL.md`
- Create: `plugins/remote-access/skills/remote-access/references/windows-openssh.md`
- Create: `plugins/remote-access/README.md`
- Modify: `.claude-plugin/marketplace.json`
- Modify: `README.md`

- [ ] **Step 1: Write skill** covering config, tool selection, Linux/Windows examples, Windows OpenSSH enable steps, SMB path rules, RDP commands, destructive command confirmation.
- [ ] **Step 2: Write README** with dependencies, install, tools table, security rules.
- [ ] **Step 3: Register plugin** in marketplace.json and root README table/install list.
- [ ] **Step 4: Run** `node scripts/check-plugins.mjs`; expect `6 个插件全部通过`（新增后为 7）。
- [ ] **Step 5: Commit** `docs(remote-access): 技能与注册`.

### Task 6: 全量验证

**Files:**
- Test: `plugins/remote-access/tests/test_remote_tools.py`

- [ ] **Step 1: Run** `python3 -m unittest plugins/remote-access/tests/test_remote_tools.py -v`; expect PASS.
- [ ] **Step 2: Run** `node scripts/check-plugins.mjs`; expect all pass.
- [ ] **Step 3: Smoke test MCP** with `printf` JSON lines for `initialize` and `tools/list`; expect `serverInfo.name == "remote"` and 6 tools.
- [ ] **Step 4: Commit** `test(remote-access): 全量验证`.
