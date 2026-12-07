# sensitive-guard

读取与提示词的敏感信息护栏。命中密钥、凭据或个人信息时，模型看到的是脱敏后的内容，原文留在原文件里。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `hooks/scripts/guard.py` | 钩子 | `Read` 前扫描目标文件，命中时把读取目标换成等长脱敏副本；用户提交消息时扫描提示词，命中则提醒模型不复述 |
| `hooks/hooks.json` | 钩子注册 | 挂 `PreToolUse`（`Read`）与 `UserPromptSubmit` |

## 安装

```bash
claude plugin install sensitive-guard@himmeltala-claude-plugins
```

项目级安装（`-s project`）与更新方式见仓库根目录的 `README.md`。

钩子在会话启动时加载，装完重开一个会话才生效。改源码后要 `claude plugin marketplace update` 再 `claude plugin update`，缓存目录不会自动跟随源目录。

## 使用

装好即生效，无需命令。

- 读取含敏感内容的文件时，钩子把读取目标换成脱敏副本，模型只看到 `*` 遮盖后的内容，原文件不改。
- 遮盖保持等长、保留换行，行号与 `offset`、`limit` 的含义不变。
- 只遮值不遮键，`password=***` 里的键名仍在，模型能看懂结构。
- 用户提示词不能改写，命中时只在模型侧追加提醒：不要复述、转写或推测这些值。
- 设 `SENSITIVE_GUARD_OFF=1` 可整体关闭。脱敏副本与日志写在 `CLAUDE_PLUGIN_DATA` 下的 `sanitized/`，没有该变量时用 `~/.cache/claude-sensitive-guard/`；日志只记文件路径与规则名，不记值。

## 规则

| 类别 | 覆盖 |
|---|---|
| 密码或令牌 | `password`、`passwd`、`pwd`、`passphrase`、`secret`、`token`、`api_key`、`access_key`、`access_token`、`secret_key`、`private_key`、`client_secret`、`auth_token`、`credential`、`authorization`、`cookie`、`session_id`、`csrf_token`、`xsrf_token`、`signature`、`salt` 等键的赋值 |
| 连接串密码 | `scheme://user:password@host`，含 JDBC 与常见 URL |
| 认证头 | `Bearer`、`Basic`、`Token` 后的凭据 |
| 私钥 | PEM 私钥块正文，保留 BEGIN/END 行 |
| 云令牌 | `AKIA`、`ghp_`/`gho_`/`ghu_`/`ghs_`/`ghr_`、`xox*`、`sk-` 开头的令牌 |
| JWT | 三段式 `eyJ...` 令牌 |
| 个人信息 | 手机号、18 位身份证号、银行卡号、车牌号、邮箱（邮箱只遮本地部分，域名保留） |

占位值不遮：`${ENV}`、`$VAR`、`<占位>`、`{{var}}`、`null`、纯星号等。

## 局限

- 只守 `Read`。`Grep`、`Bash` 里的 `cat`、`grep`、`env` 不经过本插件。
- 正则匹配有误报与漏报。误报会把代码里的同名变量值遮掉；漏报多为自定义格式的密钥。
- 模型读到的是副本，之后对含敏感字段的文件做 `Edit` 时 `old_string` 可能匹配不上原文，需要用户手工处理。
- 提示词只提醒不拦截，已进入上下文的提示词原文无法撤回。
- 不按 `name`、`code` 这类通用键遮文件内容：代码里的变量名、配置名会被一起毁掉，读完反而失真。姓名、编号、编码的脱敏放在 `database` 插件的结果里做。
