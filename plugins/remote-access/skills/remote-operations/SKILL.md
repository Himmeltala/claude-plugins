---
name: remote-operations
description: 连接 Linux 与 Windows 远程主机：SSH 执行命令、SCP 传文件、Windows 无 SSH 时 SMB 传文件、端口探测与 RDP 连接提示。触发词：远程连接、SSH、SCP、SMB、Windows 远程、远程命令、传文件、RDP、端口探测、服务器登录。
---

# 远程连接

用 `remote` MCP 的固定工具，不每次现拼 SSH、SCP、smbclient 命令。工具全名是 `mcp__plugin_remote-access_remote__<工具名>`，不要省略 `_remote` 段，否则报 `No such tool available`。

## 先看主机表

先调 `remote_hosts` 确认别名、系统、端口与传输方式。没有目标时按下面的格式补配置再重试，不要临时猜账号密码。

配置文件 `~/.config/claude-remote/hosts.json`，权限 600。

```json
{
  "hosts": {
    "win01": {
      "os": "windows",
      "host": "10.0.0.12",
      "port": 22,
      "user": "administrator",
      "password": "${ENV:WIN01_PASSWORD}",
      "shell": "cmd",
      "smb_share": "C$",
      "transport": "auto",
      "strict_host_key": false
    }
  }
}
```

- `password` 可写明文或 `${ENV:VAR}`，优先用环境变量；公钥登录写 `key_path`，可省略密码。
- `transport` 取 `auto`、`ssh`、`smb`；命令只走 SSH，`transport: "smb"` 的 Windows 主机不能执行命令。
- `shell` 取 `cmd` 或 `powershell`；用 powershell 会自动关进度条，避免非交互 SSH 下 `Write-Progress` 报错。
- `smb_share` 是 SMB 回退的共享名，如 `C$`。
- `domain` 用于 Windows 域账号。
- `output_encoding` 指定解码，如 `cp936`、`utf-16-le`；中文乱码时再试 `utf8_output: true`（先执行 `chcp 65001`）。
- 高安全环境设 `strict_host_key: true`；默认 `false`。

## 工具

| 要做什么 | 工具 |
| --- | --- |
| 看已配置主机 | `remote_hosts` |
| 看 22/445/3389/5985 通不通 | `remote_probe` |
| 执行命令 | `remote_exec` |
| 启动长任务、立即返回 | `remote_spawn` |
| 看后台任务日志 | `remote_tail` |
| 等进程结束 | `remote_wait` |
| 结束远端进程 | `remote_kill` |
| 看已监听端口 | `remote_ports` |
| 服务启停与状态 | `remote_service`，可加 `wait_port` |
| 浏览器访问远端内网端口 | `remote_tunnel_start`；`remote_tunnel_list` 查看存活隧道，用完 `remote_tunnel_stop` |
| Windows 计划任务 | `remote_schtask` |
| 上传、下载、列目录 | `remote_upload`、`remote_download`、`remote_list` |

## 命令

```json
{"alias": "linux01", "command": "systemctl status nginx --no-pager"}
{"alias": "win01", "command": "dir C:\\app"}
{"alias": "win01", "command": "Get-Service | Where-Object Status -eq 'Running'", "shell": "powershell"}
```

- 默认超时 30 秒，最大 600 秒；输出截断到 64KB。
- Windows 跑 PowerShell 用 `"shell": "powershell"`，不要把 `powershell -NoProfile -Command` 嵌进 cmd；嵌套会多一层转义，进度条还会报错。
- cmd 的 `timeout /t` 在 SSH 非交互会话里会报重定向错误，等待改用 `Start-Sleep` 配 PowerShell。
- 退出码、stdout、stderr 原样返回，不要只看 stdout；`findstr`、`netstat | findstr` 无匹配返回 1 属正常。
- PowerShell 的 CLIXML 包装已解析为纯文本，不用自己拆 `<Objs>`。
- 删除、关机、重启、格式化、覆盖系统文件前先向用户确认。

## 长任务

超过几十秒的命令（下载、安装、构建）不要用 `remote_exec` 硬等，超时后远端子进程可能残留。

```json
{"alias": "win01", "command": "ollama pull qwen3-coder:30b", "log": "D:\\logs\\pull.log"}
{"alias": "win01", "path": "D:\\logs\\pull.log", "lines": 20, "strip_ansi": true}
{"alias": "win01", "pid": 12345, "timeout": 120, "log": "D:\\logs\\pull.log"}
```

返回 `pid`、`logPath`（Windows 另有 `errPath`）。之后用 `remote_tail` 看日志、`remote_wait` 等退出、`remote_kill` 结束进程。

- Linux 用 `nohup sh -c ... &`，Windows 用 WMI `Win32_Process.Create` 启动，都不随 SSH 断开；Windows 身份是登录用户，stdout 与 stderr 合并写入 `logPath`，不要用 `Start-Process`（会随会话被杀）。
- 需要开机自启或重启后仍运行，另用计划任务，不在 `remote_spawn` 范围。
- 拉取、安装类输出带控制序列，`strip_ansi: true` 后再判断进度。轮询按间隔来；`remote_wait` 最多等 570 秒，返回 `exited` 或 `timeout`，超时不代表进程已死。

## 服务与计划任务

```json
{"alias": "linux01", "action": "status", "name": "nginx"}
{"alias": "win01", "action": "restart", "name": "Spooler"}
{"alias": "win01", "action": "create", "name": "MyJob", "command": "D:\\app\\run.bat", "trigger": "startup"}
```

- `remote_service` 动作：`list`、`status`、`start`、`stop`、`restart`；Linux 走 systemctl，Windows 走 Get-Service。`wait_port` 等端口打开，配 `wait_timeout`（默认 30 秒，最大 570）。
- `remote_schtask` 仅 Windows，动作 `list`、`query`、`create`、`run`、`delete`、`enable`、`disable`；`trigger` 取 `startup`（默认）、`logon`、`once`，`once` 必须给 `start_time`（`yyyy-MM-dd HH:mm`）。

## 传文件

```json
{"alias": "linux01", "local": "/tmp/app.jar", "remote": "/opt/app/app.jar"}
{"alias": "win01", "local": "/tmp/a.txt", "remote": "C:\\Users\\Administrator\\Desktop\\a.txt"}
{"alias": "win01", "remote": "C:\\logs\\app.log", "local": "/tmp/app.log"}
```

- 上传默认不覆盖远端同名文件，下载默认不覆盖本地；需要覆盖传 `overwrite: true`。上传默认自动建缺失父目录，不想建传 `create_dirs: false`。
- 重复部署用 `if_changed: true`：SHA256 相同跳过并返回 `skipped`，仅限 SSH 单文件，SMB 不支持。
- 传输默认超时 300 秒，可用 `timeout` 调到最大 3600 秒。
- Windows 有 SSH 走 SCP；只有 SSH 连接失败（退出码 255）且配了 `smb_share` 才回退 SMB，认证或路径错误直接报出。SMB 不支持目录，先打包。
- `remote_upload` 传 `backup: true` 时覆盖前在远端备份，结果带 SHA256。SMB 路径可写共享相对路径。

## RDP

`remote_probe` 看到 3389 开放后给用户连接命令，MCP 不操作图形桌面：

```text
Windows：mstsc /v:10.0.0.12
Linux：xfreerdp /v:10.0.0.12 /u:administrator /p:<密码> /f
```

## Windows 没有 SSH

`remote_exec` 报「Windows 主机未开启 OpenSSH」时，按 `references/windows-openssh.md` 让用户在桌面启用 sshd、放行 22 端口后重试；不要在 SMB 上找命令执行的替代方案。

## 排障

1. `remote_probe` 看端口。
2. 命令失败看退出码与 stderr；SSH 255 多为网络、端口、账号或主机指纹问题。
3. SMB 失败看共享名、账号权限与路径映射。
4. 需要复盘看 `~/.local/state/claude-remote/remote-access.log`；默认只有元数据，设 `REMOTE_ACCESS_LOG_LEVEL=debug` 才记截断后的命令与输出。
5. 密码错误不重试轰炸账号；让用户核对或改用密钥。
6. 工具执行失败以 `isError` 结果返回，错误信息在 `content`；参数不合法按 JSON-RPC 协议错误返回。

## 命令截图（证据）

把执行过的命令与返回做成终端面板截图时，用 `${CLAUDE_PLUGIN_ROOT}/cli/command_shot.py` 生成 HTML，再由浏览器插件截图。一条命令一张图，只放 `remote_exec` 的真实 `command`、`stdout`、`stderr`；默认提示符 `root@linux:~#`，不遮内容，不加窗口标题栏与说明文字。规格与流程见 `references/command-screenshot.md`。

## 安全

- 不把密码写进仓库、日志、命令参数或回复；`remote_hosts` 与工具结果不回显密码。
- 启停服务、建删计划任务、删除文件等变更操作，先向用户确认。
- 主机指纹默认 `accept-new`；高安全环境在配置里设 `strict_host_key: true`。
