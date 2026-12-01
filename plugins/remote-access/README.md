# remote-access

Linux 与 Windows 远程连接 MCP。固定提供 SSH 命令、SCP/SMB 文件传输、端口探测与 RDP 提示，避免每次从零拼命令。

## 依赖

- Python 3.9 及以上
- `ssh`、`scp`、`sshpass`
- `smbclient`（Windows 无 SSH 时传文件）
- 不依赖第三方 Python 包，协议层用标准库手写

```bash
command -v ssh scp sshpass smbclient
```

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
    "win185": {
      "os": "windows",
      "host": "11.1.1.185",
      "port": 22,
      "user": "administrator",
      "password": "${ENV:WIN185_PASSWORD}",
      "shell": "cmd",
      "smb_share": "C$",
      "transport": "auto"
    }
  }
}
```

- `password` 支持明文或 `${ENV:VAR}`。
- `key_path` 走公钥，优先于密码。
- `transport`：`auto`、`ssh`、`smb`；命令只走 SSH。
- `strict_host_key: true` 时严格校验主机指纹。

也可用 `REMOTE_ACCESS_CONFIG` 指定其他配置文件路径。

## 工具

| 工具 | 用途 |
| --- | --- |
| `remote_hosts` | 列出别名与连接信息，不含密码 |
| `remote_probe` | 探测 22/445/3389/5985 |
| `remote_exec` | SSH 执行命令，返回退出码、stdout、stderr |
| `remote_upload` | 上传文件，优先 SCP，Windows 可回退 SMB |
| `remote_download` | 下载文件，默认不覆盖本地 |
| `remote_list` | 列远端目录 |

## 示例

```json
{"alias": "linux01", "command": "df -h"}
{"alias": "win185", "command": "Get-Service", "shell": "powershell"}
{"alias": "win185", "local": "/tmp/a.txt", "remote": "C:\\Users\\Administrator\\a.txt"}
{"alias": "win185", "remote": "C:\\logs\\app.log", "local": "/tmp/app.log"}
```

## 安全约定

- 密码经 `SSHPASS` 环境变量或临时 `smbclient -A` 文件传递，不放进 argv。
- 工具结果不返回密码。
- 下载默认拒绝覆盖本地文件。
- 命令默认 30 秒超时，最大 600 秒；输出截断到 64KB。
- 删除、关机、重启等危险命令由 skill 要求先确认。
- Windows 未开 OpenSSH 时，命令工具直接报错；按 `skills/remote-access/references/windows-openssh.md` 启用。

## 安装

```bash
claude plugin install remote-access@himmeltala-claude-plugins
```

## 测试

```bash
python3 -m unittest plugins/remote-access/tests/test_remote_tools.py -v
```
