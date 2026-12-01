# Windows 开启 OpenSSH Server

适用于 Windows 10/11 与 Windows Server 2019 及以上。需要管理员权限的 PowerShell。

## 安装与启动

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Start-Service sshd
Set-Service -Name sshd -StartupType Automatic
```

## 放行防火墙

```powershell
New-NetFirewallRule -Name sshd -DisplayName "OpenSSH Server (sshd)" -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22
```

如果已有规则，先查：

```powershell
Get-NetFirewallRule -Name sshd
```

## 验证

本机：

```powershell
Get-Service sshd
Test-NetConnection -ComputerName localhost -Port 22
```

远端：

```bash
ssh administrator@<IP>
```

## 用户与默认目录

- 管理员账号登录后一般落在 `C:\Users\<用户>`。
- 默认 shell 是 `cmd`；需要 PowerShell 时在 MCP 里传 `"shell": "powershell"`，插件会用 `-EncodedCommand` 避免引号问题。
- 若账号是域账号，用户名可写 `DOMAIN\\user`。

## 常见问题

| 现象 | 处理 |
|---|---|
| 22 拒绝连接 | `sshd` 未启动或防火墙未放行 |
| 登录被拒 | 账号密码错误、账号无远程登录权限、或仅允许密钥 |
| 中文乱码 | 客户端统一 UTF-8；Windows 命令输出按 UTF-8 读取 |
| 首次连接卡住 | 关闭交互式指纹确认，插件默认 `StrictHostKeyChecking=accept-new` |

## 关闭 SSH（可选）

```powershell
Stop-Service sshd
Set-Service -Name sshd -StartupType Disabled
```
