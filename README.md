# himmeltala-claude-plugins

Claude Code 插件市场。十个插件，分四类：写作与分析规范、版本控制约束、文件与远程操作工具、敏感信息护栏。

## 插件索引

| 插件 | 管什么 |
| --- | --- |
| [`commit-guarding`](plugins/commit-guarding/README.md) | 版本控制约束：提交信息单行并带 feat、fix、docs 等类型前缀；提交或推送前先拉最新、解决冲突 |
| [`comment-conventions`](plugins/comment-conventions/README.md) | 注释规范：默认不写、写则一行、只讲本段代码、禁装饰；编辑文件时整文件顺手清干净；附带文件头批量补齐脚本 |
| [`writing-conventions`](plugins/writing-conventions/README.md) | 中文写作：用词、标点符号、语序符合中文；禁符号代字与翻译腔，中英混排加空格 |
| [`architecture-reviewing`](plugins/architecture-reviewing/README.md) | 代码架构：边界、单向数据流、状态归属、组合与抽象时机、质量约束前置；前端部分框架无关 |
| [`session-renamer`](plugins/session-renamer/README.md) | 会话标题：在后台按对话内容重新概括并经钩子回填；用户 `/rename` 过的会话自动停手 |
| [`office`](plugins/office/README.md) | Word 与 Excel 命令行工具：结构检查、整篇生成、Markdown 转 docx、占位符与表格填充、模板写行与局部写入 |
| [`database`](plugins/database/README.md) | MySQL 与虚谷数据库命令行工具：查询、建表、改表、表字段与 schema 查看；连接走参数、配置文件或环境变量；查询结果默认按列脱敏 |
| [`browser`](plugins/browser/README.md) | 无头浏览器 MCP：Chromium 导航、点击、输入、下拉、翻页、等待、截图、滚动、上传与登录态注入 |
| [`remote-access`](plugins/remote-access/README.md) | Linux 与 Windows 远程连接 MCP：SSH 命令、SCP/SMB 文件传输、端口探测与 RDP 提示；密码不回显 |
| [`sensitive-guard`](plugins/sensitive-guard/README.md) | 敏感信息护栏：读取命中密钥、凭据或个人信息时改读等长脱敏副本；提示词命中时提醒模型不复述 |

每个插件目录下的 `README.md` 统一按「组件、安装、使用」组织，工具细节与边界写在后半段。

## 安装

市场源是 GitHub 上的 `Himmeltala/claude-plugins` 仓库，市场名 `himmeltala-claude-plugins`：

```bash
claude plugin marketplace add Himmeltala/claude-plugins
claude plugin install commit-guarding@himmeltala-claude-plugins
claude plugin install comment-conventions@himmeltala-claude-plugins
claude plugin install writing-conventions@himmeltala-claude-plugins
claude plugin install architecture-reviewing@himmeltala-claude-plugins
claude plugin install session-renamer@himmeltala-claude-plugins
claude plugin install office@himmeltala-claude-plugins
claude plugin install database@himmeltala-claude-plugins
claude plugin install browser@himmeltala-claude-plugins
claude plugin install remote-access@himmeltala-claude-plugins
claude plugin install sensitive-guard@himmeltala-claude-plugins
```

只想在部分项目里启用时，在该项目目录下加 `-s project` 装到项目级：

```bash
claude plugin install commit-guarding@himmeltala-claude-plugins -s project
```

更新时先更新市场源，再更新插件，之后重启会话：

```bash
claude plugin marketplace update himmeltala-claude-plugins
claude plugin update <插件名>@himmeltala-claude-plugins
```

## 使用

技能多数会自动触发，不必记命令。各插件的组件、显式调用路径与适用范围，写在各插件目录下的 `README.md` 里。
