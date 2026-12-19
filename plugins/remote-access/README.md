# remote-access

Linux 与 Windows 远程连接 MCP。固定提供 SSH 命令、SCP/SMB 文件传输、端口探测与 RDP 提示，避免每次从零拼命令。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `remote-operations` | 技能 | 主机配置、命令执行、文件传输与端口探测的选用规则 |
| `remote` | MCP | SSH、SCP、SMB、端口探测、后台任务与隧道 |
| `cli/command_shot.py` | 命令 | 把真实执行结果生成终端面板 HTML，供浏览器截图 |
| `cli/command_shot_template.html` | 模板 | 截图页样式，可直接改 |

## 安装

依赖：

- Python 3.9 及以上
- `ssh`、`scp`、`sshpass`
- `smbclient`（Windows 无 SSH 时传文件）
- 不依赖第三方 Python 包，协议层用标准库手写

```bash
command -v ssh scp sshpass smbclient
claude plugin install remote-access@himmeltala-claude-plugins
```

项目级安装（`-s project`）与更新方式见仓库根目录的 `README.md`。

## 使用

先在 `hosts.json` 里登记主机，再按任务调用工具：

```json
{"alias": "linux01", "command": "df -h"}
{"alias": "win01", "command": "Get-Service", "shell": "powershell"}
{"alias": "win01", "local": "/tmp/a.txt", "remote": "C:\\Users\\Administrator\\a.txt"}
```

`shell: "powershell"` 会自动加 `$ProgressPreference='SilentlyContinue'`，避免非交互 SSH 下 `Write-Progress` 报控制台错误。

## 配置

配置文件：`~/.config/claude-remote/hosts.json`，建议权限 600。

```json
{
  "hosts": {
    "linux01": {
      "os": "linux",
      "host": "10.0.0.11",
      "port": 22,
      "user": "root",
      "password": "${ENV:LINUX01_PASSWORD}"
    },
    "win01": {
      "os": "windows",
      "host": "10.0.0.12",
      "port": 22,
      "user": "administrator",
      "password": "${ENV:WIN01_PASSWORD}",
      "shell": "cmd",
      "smb_share": "C$",
      "transport": "auto"
    }
  }
}
```

| 字段 | 说明 |
|---|---|
| `host`、`user` | 必填 |
| `os` | `linux` 或 `windows`，默认 `linux` |
| `port` | SSH 端口，默认 22 |
| `password` | 明文或 `${ENV:VAR}`，优先用环境变量 |
| `key_path` | 公钥登录，优先于密码 |
| `transport` | `auto`、`ssh`、`smb`；命令只走 SSH |
| `shell` | `cmd` 或 `powershell`，默认 `cmd` |
| `smb_share` | SMB 共享名，如 `C$`；无 SSH 时的文件回退 |
| `domain` | Windows 域账号的域 |
| `strict_host_key` | `true` 时严格校验主机指纹，默认 `false` |
| `output_encoding` | 强制输出解码，如 `cp936`、`utf-16-le`；默认依次尝试 UTF-8、带 BOM 或 NUL 的 UTF-16、GB18030 |
| `utf8_output` | `true` 时 Windows cmd 命令前加 `chcp 65001>nul`，减少中文乱码 |

也可用 `REMOTE_ACCESS_CONFIG` 指定其他配置文件路径。

Claude Code 中插件 MCP 工具全名是 `mcp__plugin_remote-access_remote__<工具名>`，下表使用服务器原始工具名。

## 工具

| 工具 | 用途 |
| --- | --- |
| `remote_hosts` | 列出别名与连接信息，不含密码 |
| `remote_probe` | 探测 22/445/3389/5985 |
| `remote_exec` | SSH 执行命令，返回退出码、stdout、stderr；`strip_ansi` 去控制序列 |
| `remote_spawn` | 后台启动长任务，返回 pid 与日志路径，不随 SSH 断开 |
| `remote_tail` | 读远端文件末尾若干行，轮询后台任务日志 |
| `remote_wait` | 等进程退出，最多 570 秒，可返回日志尾部 |
| `remote_kill` | 按 pid 结束远端进程，Windows 连子进程一起杀 |
| `remote_ports` | 列出远端监听端口 |
| `remote_service` | 服务列表、状态、启停、重启（systemd / Windows 服务）；`wait_port` 等端口就绪 |
| `remote_schtask` | Windows 计划任务增删查启停 |
| `remote_upload` | 上传文件，优先 SCP，Windows 可回退 SMB；默认不覆盖远端，`if_changed` 按 SHA256 跳过相同文件，`backup` 覆盖前备份原文件，结果带 SHA256 |
| `remote_download` | 下载文件，默认不覆盖本地 |
| `remote_list` | 列远端目录 |
| `remote_tunnel_start` | 建立 SSH 本地端口转发，返回隧道 id |
| `remote_tunnel_list` | 列出存活隧道 |
| `remote_tunnel_stop` | 关闭隧道 |

## 传输与回退

- 命令只走 SSH；`transport: "smb"` 的 Windows 主机不能执行命令。
- Windows 有 SSH 时文件走 SCP；只有 SSH 连接失败（退出码 255）且配了 `smb_share` 才回退 SMB。认证、权限、路径错误原样返回。
- SMB 不支持目录，先打包再传。
- 上传默认拒绝覆盖远端文件，下载默认拒绝覆盖本地文件；需要覆盖传 `overwrite: true`。上传默认自动建缺失父目录，不想建传 `create_dirs: false`。
- 重复部署用 `if_changed: true`：SHA256 相同跳过并返回 `skipped`，仅限 SSH 单文件，SMB 不支持。
- 命令默认 30 秒超时，最大 600 秒；文件传输默认 300 秒，最大 3600 秒；输出截断到 64KB。

## 安全约定

- 密码经 `SSHPASS` 环境变量或临时 `smbclient -A` 文件传递，不放进 argv。
- 工具结果不返回密码。
- 删除、关机、重启等危险命令先向用户确认。
- Windows 未开 OpenSSH 时，命令工具直接报错；按 `skills/remote-operations/references/windows-openssh.md` 启用。
- RDP 只给出连接命令，MCP 不操作图形桌面。

## 返回约定

- `remote_exec`、`remote_list`：连接成功即返回结果；非零退出码放在 `exitCode`，由调用方判断。
- 失败以 `isError: true` 的工具结果返回，错误信息在 `content`；参数不合法按协议错误返回，服务不中断。
- `remote_upload`、`remote_download`：SCP 失败后 SMB 回退成功时，结果带 `scpError` 保留原始错误。
- `remote_probe`、`remote_hosts`：只返回探测与清单数据，不执行变更。

## 命令截图

`cli/command_shot.py` 只渲染 HTML，不连接主机，也不执行命令；截图由 `browser` 插件打开 `file://` 完成。

```bash
python3 cli/command_shot.py render --json '{"command":"df -h","stdout":"Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 40G 12G 26G 32% /\n","out":"/tmp/df.html"}'
```

一条命令一张图，只放 `remote_exec` 的真实 `command`、`stdout`、`stderr`；默认提示符 `root@linux:~#`，不遮内容，不加窗口标题栏与说明文字。规格与流程见 `skills/remote-operations/references/command-screenshot.md`。

## 日志

默认写 `~/.local/state/claude-remote/remote-access.log`，JSON Lines，按 5MB × 3 个文件轮转，权限 600。

- `REMOTE_ACCESS_LOG`：换日志路径。
- `REMOTE_ACCESS_LOG_LEVEL=debug`：额外记命令与截断后的 stdout/stderr；仍会脱敏 `password`、`SSHPASS`、`Authorization` 等字段。
- 默认只记元数据：工具名、alias、耗时、退出码、transport、字节数、异常类型与消息。不记完整命令与输出。

## 测试

```bash
python3 -m unittest plugins/remote-access/tests/test_remote_tools.py -v
```
