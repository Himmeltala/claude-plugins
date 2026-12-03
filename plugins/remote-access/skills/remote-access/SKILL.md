---
name: remote-access
description: 连接 Linux 与 Windows 远程主机：SSH 执行命令、SCP 传文件、Windows 无 SSH 时 SMB 传文件、端口探测与 RDP 连接提示。触发词：远程连接、SSH、SCP、SMB、Windows 远程、远程命令、传文件、RDP、端口探测、服务器登录。
---

# 远程连接

用 `remote` MCP 的固定工具，不每次现拼 SSH、SCP、smbclient 命令。

工具全名固定为 `mcp__plugin_remote-access_remote__<工具名>`。不要省略 `_remote` 服务器段，写成 `mcp__plugin_remote-access__...` 会报 `No such tool available`。

## 先看主机表

先调 `remote_hosts`，确认别名、系统、端口、传输方式。没有目标别名时，按下面格式补配置，再重试；不要临时猜账号密码。

配置文件：`~/.config/claude-remote/hosts.json`，权限 600。

```json
{
  "hosts": {
    "win185": {
      "os": "windows",
      "host": "11.1.1.185",
      "port": 22,
      "user": "administrator",
      "password": "${ENV:WIN185_PASSWORD}",
      "shell": "cmd",
      "smb_share": "C$",
      "transport": "auto",
      "strict_host_key": false
    }
  }
}
```

- `password` 可写明文，也可写 `${ENV:VAR}`；优先用环境变量。
- 公钥登录写 `key_path`，可省略 `password`。
- `transport`：`auto`、`ssh`、`smb`。命令只走 SSH；文件在 Windows 上可回退 SMB。
- `shell`：`cmd` 或 `powershell`。用 `powershell` 会自动关掉进度条，避免 `Write-Progress` 报错。
- `output_encoding`：输出解码，如 `cp936`、`utf-16-le`；`utf8_output: true` 会先执行 `chcp 65001`，中文乱码时优先试这两个。

## 选工具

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
| 服务启停与状态 | `remote_service`，可加 `wait_port` 等端口就绪 |
| 浏览器访问远端内网端口 | `remote_tunnel_start`，用完 `remote_tunnel_stop` |
| Windows 计划任务 | `remote_schtask` |
| 上传文件 | `remote_upload` |
| 下载文件 | `remote_download` |
| 列目录 | `remote_list` |

## 命令

Linux：

```json
{"alias": "linux01", "command": "systemctl status nginx --no-pager"}
```

Windows cmd：

```json
{"alias": "win185", "command": "dir C:\\app"}
```

Windows PowerShell：

```json
{"alias": "win185", "command": "Get-Service | Where-Object Status -eq 'Running'", "shell": "powershell"}
```

- 默认超时 30 秒，最大 600 秒。
- Windows 上跑 PowerShell 用 `"shell": "powershell"`，不要把 `powershell -NoProfile -Command` 嵌进 cmd。嵌套会多一层引号转义，进度条在非交互 SSH 下还会报 `Write-Progress ... 拒绝访问`。
- cmd 的 `timeout /t` 在 SSH 非交互会话里会报“不支持输入重新定向”，等待改用 `Start-Sleep`（配合 `shell: "powershell"`）。
- 退出码、stdout、stderr 原样返回；不要只看 stdout。`findstr`、`netstat | findstr` 无匹配时返回 1 属正常。
- PowerShell 的 CLIXML 包装会在插件内解析成纯文本，不用再自己拆 `<Objs>`。
- 删除、关机、重启、格式化、覆盖系统文件前先向用户确认。

## 长任务

超过几十秒的命令（下载、安装、构建）不要直接 `remote_exec` 硬等，超时后远端子进程可能残留。

```json
{"alias": "win185", "command": "ollama pull qwen3-coder:30b", "log": "D:\\logs\\pull.log"}
```

返回 `pid`、`logPath`（Windows 另有 `errPath`）。之后：

```json
{"alias": "win185", "path": "D:\\logs\\pull.log", "lines": 20, "strip_ansi": true}
{"alias": "win185", "pid": 12345, "force": true}
```

- Linux 用 `nohup sh -c ... &` 启动，进程不随 SSH 断开。
- Windows 用 WMI `Win32_Process.Create` 启动，进程不随 SSH 断开，身份是登录用户；stdout 与 stderr 合并写入 `logPath`。`Start-Process` 起的子进程会随会话被杀，不要用。
- 需要开机自启或重启后仍运行，另行用计划任务，不在 `remote_spawn` 范围内。
- 拉取、安装类命令的输出带终端控制序列，用 `strip_ansi: true` 去掉，再判断进度。
- 轮询日志按时间间隔来，不要连续刷；也可以 `remote_wait` 一次等到进程退出，`{"alias": "win185", "pid": 12345, "timeout": 120, "log": "D:\\logs\\pull.log"}`。
- `remote_wait` 最多等 570 秒，返回 `status` 为 `exited` 或 `timeout`；超时不代表进程已死，要停用 `remote_kill`。

## 服务与计划任务

```json
{"alias": "linux01", "action": "status", "name": "nginx"}
{"alias": "win185", "action": "restart", "name": "Spooler"}
{"alias": "win185", "action": "create", "name": "MyJob", "command": "D:\\app\\run.bat", "trigger": "startup"}
```

- `remote_service` 动作：`list`、`status`、`start`、`stop`、`restart`。Linux 走 systemctl，Windows 走 Get-Service/Start-Service。传 `wait_port` 会等该端口打开。
- `remote_upload` 传 `backup=true` 时覆盖前在远端备份原文件；结果带 sha256。
- `remote_schtask` 仅 Windows，动作：`list`、`query`、`create`、`run`、`delete`、`enable`、`disable`。`trigger` 取 `startup`（默认）、`logon`、`once`；`once` 必须给 `start_time`，格式 `yyyy-MM-dd HH:mm`。
- 启停服务、建删计划任务属于变更操作，先向用户确认。

## 传文件

```json
{"alias": "linux01", "local": "/tmp/app.jar", "remote": "/opt/app/app.jar"}
{"alias": "win185", "local": "/tmp/a.txt", "remote": "C:\\Users\\Administrator\\Desktop\\a.txt"}
{"alias": "win185", "remote": "C:\\logs\\app.log", "local": "/tmp/app.log"}
```

- 上传默认不覆盖远端同名文件，下载默认不覆盖本地文件；需要覆盖传 `"overwrite": true`。重复部署同一路径时必须显式传，否则上传会被拒绝。
- 上传默认自动创建缺失的父目录；不想让插件建目录时传 `"create_dirs": false`。
- 重复部署同一文件用 `"if_changed": true`：SHA256 相同则跳过（返回 `skipped`），不同则覆盖。仅限 SSH 单文件，SMB 不支持。
- 文件传输默认超时 300 秒，可用 `timeout` 调整，最大 600 秒。
- Windows 有 SSH 时走 SCP；只有 SSH 连接失败（退出码 255）且配置了 `smb_share` 时才回退 SMB，认证或路径错误直接报出。
- SMB 上传不支持目录，目录先打包。
- SMB 路径：`C:\Users\a.txt` 自动映射共享 `C$` 与路径 `Users/a.txt`；配置 `smb_share` 后可写共享相对路径。

## RDP

`remote_probe` 看到 3389 开放后，给用户连接命令：

```text
Windows：mstsc /v:11.1.1.185
Linux：xfreerdp /v:11.1.1.185 /u:administrator /p:<密码> /f
```

MCP 不操作图形桌面，只做端口探测与命令提示。

## Windows 没有 SSH

`remote_exec` 报“Windows 主机未开启 OpenSSH”时，按 `references/windows-openssh.md` 让用户在 Windows 桌面里启用 sshd、放行 22 端口，再重试。不要在 SMB 上找命令执行替代方案。

## 排障顺序

1. `remote_probe` 看端口。
2. 命令失败看退出码与 stderr；SSH 255 多为网络、端口、账号或主机指纹问题。
3. SMB 失败看共享名、账号权限、路径映射。
4. 需要复盘时看 `~/.local/state/claude-remote/remote-access.log`；默认只有元数据，设 `REMOTE_ACCESS_LOG_LEVEL=debug` 才记截断后的命令与输出。
5. 密码错误不重试轰炸账号；让用户核对或改用密钥。

## 安全

- 不把密码写进仓库、日志、命令参数或回复。
- `remote_hosts` 与工具结果不回显密码。
- 主机指纹默认 `accept-new`；高安全环境在配置里设 `strict_host_key: true`。
