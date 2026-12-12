# session-title

按对话内容自动更新 Claude Code 会话标题；用户手动 `/rename` 后永久停手。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `title-rules` | 技能 | 标题生成规则、开关与排查顺序 |
| `session-title.sh` | 钩子 | 用户提交消息时回填旧标题，并按间隔派后台任务 |
| `title-worker.sh` | 后台任务 | 调用 `claude -p` 概括标题，写入下次回填的 pending 值 |

## 安装

```bash
claude plugin install session-title@himmeltala-claude-plugins
```

项目级安装（`-s project`）与更新方式见仓库根目录的 `README.md`。

钩子在会话启动时加载，装完要重开一个会话才生效。改源码后先 `claude plugin marketplace update` 再 `claude plugin update`，缓存目录不会跟随源目录。

## 使用

装好即生效，无需命令。新会话第一轮就会排期生成，不必等满间隔。

## 解决什么问题

Claude Code 自带的标题只在首轮生成一次，之后全程不变。长会话换了主题，`/resume` 列表里仍挂着开头的名字。本插件在后台按对话内容重新概括，通过 `UserPromptSubmit` 钩子把新标题写回会话。

## 行为

- 用户每次提交消息，钩子先回填上次生成的标题，再判断要不要重新生成。
- 生成走一次无状态的 `claude -p` 调用，读首条提问与最近十二轮对话，产出十几个字的短语。
- 标题写成 `项目名:标题`，项目名取会话工作目录的最后一段（如 `demo-project:示例查询接口`）；取不到目录名时只写标题。前缀不占标题的字数上限。
- 生成约三秒，放在后台完成，标题滞后一轮；两次生成至少间隔 2 分钟。
- 只有用户亲自提交的消息才触发；loop、定时唤醒、消息注入这类轮次不算。
- 同一会话上一轮生成未结束时跳过，避免并发模型调用。
- 用户 `/rename` 过后永久停手。钩子写入的标题同样是 `custom-title`，与 `/rename` 的结果在 transcript 里无法区分，只能拿最后一条记录与插件上次回填的值比对。
- 清过缓存的老会话会被当成手动命名过，同样停手。
- `/clear` 或从已有会话续开时继承来的标题不算手动命名，插件认出来后照常生成，避免两个会话一直同名。

## 开关

三个环境变量，写在启动 `claude` 的那个 shell 里：

| 变量 | 作用 | 默认 |
|---|---|---|
| `SESSION_NAMING_OFF=1` | 关掉生成，已回填的标题保留 | 不开 |
| `SESSION_NAMING_INTERVAL` | 每隔几次提问重新概括 | `4` |
| `SESSION_NAMING_MODEL` | 后台概括用的模型 | 当前默认模型 |

## 局限

- 只在终端 CLI 下可靠；VS Code 扩展自己的 AI 标题可能覆盖钩子设置的值。
- 需要 `python3` 与 `claude` 命令；缺失或调用失败时静默保留旧标题，不报错。
- 状态文件按会话存在 `CLAUDE_PLUGIN_DATA`（默认 `~/.cache/claude-session-naming`），清掉就会重新开始。
