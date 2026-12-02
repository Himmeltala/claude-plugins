# himmeltala-claude-plugins

| 插件 | 管什么 |
| --- | --- |
| `commit-guarding` | 版本控制约束：提交信息单行并带 feat、fix、docs 等类型前缀；提交或推送前先拉最新、解决冲突 |
| `comment-conventions` | 注释规范：默认不写、写则一行、只讲本段代码、禁装饰；编辑文件时整文件顺手清干净 |
| `writing-conventions` | 中文写作：用词、标点符号、语序符合中文；禁符号代字与翻译腔，中英混排加空格 |
| `architecture-reviewing` | 代码架构：边界、单向数据流、状态归属、组合与抽象时机、质量约束前置；前端部分框架无关 |
| `session-renamer` | 会话标题：在后台按对话内容重新概括并经钩子回填；用户 `/rename` 过的会话自动停手 |
| `office` | Word 与 Excel 通用 MCP：结构检查、整篇生成、Markdown 转 docx、占位符与表格填充、Excel 模板写行与局部写入；特殊排版仍写脚本 |
| `database` | MySQL 与虚谷数据库 MCP：查询、建表/改表、列表、字段、schema 查看；连接通过参数、会话内注册或环境变量配置 |
| `browser` | 无头浏览器 MCP：Chromium 导航、点击、输入、下拉、翻页、等待、截图、滚动、上传与登录态注入 |
| `remote-access` | Linux 与 Windows 远程连接：SSH 命令、SCP/SMB 文件传输、端口探测与 RDP 提示；密码不回显，Windows 无 SSH 时文件可回退 SMB |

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

技能多数会自动触发，不必记命令。各插件的显式调用路径、触发词与适用范围，写在各插件目录下的 README 里。
