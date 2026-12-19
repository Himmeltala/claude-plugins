# Claude 技能定义

## 是什么

技能（Skill）是 Claude 按需加载的一组指令、流程与资源，以 `SKILL.md` 为核心文件。技能描述先进入模型上下文，模型判断任务相关后再读取正文与附带文件，因此可以把长流程与参考资料放在正文和附件里，不占用常驻上下文。Claude Code 技能遵循 Agent Skills 开放标准，并扩展了调用控制、子代理执行与动态上下文注入等能力。

原有 `.claude/commands/*.md` 自定义命令已经并入技能模型，仍可继续使用；新流程优先写成技能，因为技能目录可以携带脚本与参考资料。

## 存放位置

| 位置 | 路径 | 适用会话 |
|---|---|---|
| 企业 | 托管设置目录下的 `.claude/skills/<技能名>/SKILL.md` | 组织部署的所有用户 |
| 个人 | `~/.claude/skills/<技能名>/SKILL.md` | 当前用户的所有项目 |
| 项目 | `.claude/skills/<技能名>/SKILL.md` | 当前仓库会话 |
| 子目录 | `<子目录>/.claude/skills/<技能名>/SKILL.md` | 在该子目录启动会话，或模型读写该子目录文件后加载 |
| 附加目录 | `--add-dir` 或 `/add-dir` 目录下的 `.claude/skills/<技能名>/SKILL.md` | 当前会话 |
| 插件 | `<插件根>/skills/<技能名>/SKILL.md` | 启用插件的会话，调用名为 `/插件名:技能名` |

- 项目技能从启动目录向上加载到仓库根目录；子目录技能在模型首次接触该子目录文件后才加载。
- 企业、个人、项目目录的技能文件夹可以是符号链接，同一目标只加载一次。
- 保留目录名 `synced` 与 `anthropic-skills`，普通技能不要使用。
- 同名冲突时优先级为企业、个人、项目；技能优先于同名 `.claude/commands/` 命令；插件技能带插件命名空间，可以与其他技能共存。
- 同名项目与子目录技能冲突时，`/名称` 运行项目级技能，子目录版本用 `/相对路径:名称` 调用。

## 目录结构

```text
skills/
└── skill-name/
    ├── SKILL.md
    ├── references/
    │   └── detail.md
    ├── scripts/
    │   └── tool.mjs
    └── assets/
        └── template.txt
```

- `SKILL.md` 是入口，包含 YAML frontmatter 与 Markdown 正文；frontmatter 必须从文件第一行的 `---` 开始。
- `SKILL.md` 只放概览、流程与附件导航，建议控制在 500 行以内；长资料放独立文件，脚本放 `scripts/`，素材放 `assets/`。
- 在正文中引用附带文件并说明用途，例如 `[reference.md](reference.md)`，模型按需读取。
- 附带文件路径相对技能目录；插件技能可以用 `${CLAUDE_SKILL_DIR}` 引用技能目录，用 `${CLAUDE_PLUGIN_ROOT}` 引用插件根目录。

## SKILL.md 格式

```markdown
---
name: skill-name
description: 说明技能做什么，以及用户在什么场景下使用。
---

# 技能标题

按步骤写清操作流程、约束与输出要求。
```

### Frontmatter 字段

所有字段都是可选的，只推荐写 `description`；未识别的字段会被忽略。字段名使用小写连字符，`when_to_use` 例外。布尔字段接受 `true`、`false`、`yes`、`no`、`on`、`off`、`1`、`0`。

| 字段 | 默认可调用性 | 作用 |
|---|---|---|
| `name` | 目录名或插件名末段 | `/` 菜单中的命令名；个人与项目技能不写时取目录名，插件技能中替换最后一段，插件前缀保留 |
| `description` | 正文首个非空行 | 技能做什么与何时使用；模型据此决定是否自动加载；与 `when_to_use` 合并后在技能列表中截断到 1536 字符 |
| `when_to_use` | 无 | 补充触发短语或示例请求，追加到 `description`，计入 1536 字符上限 |
| `argument-hint` | 无 | 自动补全时的参数提示，如 `[issue-number]` |
| `arguments` | 无 | 命名位置参数，供 `$name` 替换；空格分隔字符串或 YAML 列表 |
| `disable-model-invocation` | `false` | 设为 `true` 时只允许用户通过 `/名称` 调用，模型不能自动加载，也不能预加载到子代理 |
| `user-invocable` | `true` | 设为 `false` 时从 `/` 菜单隐藏，用户不能直接调用，只供模型使用 |
| `allowed-tools` | 无 | 技能激活期间无需确认即可使用的工具，空格或逗号分隔字符串或 YAML 列表 |
| `disallowed-tools` | 无 | 技能激活期间拒绝使用的工具，空格或逗号分隔字符串或 YAML 列表 |
| `model` | 当前模型 | 用户通过 `/名称` 调用时的模型；可写 `/model` 支持的值或 `inherit` |
| `effort` | 当前级别 | 当前回合后续的推理强度：`low`、`medium`、`high`、`xhigh`、`max` |
| `context` | 无 | 设为 `fork` 时在分叉子代理上下文中执行 |
| `agent` | 无 | 配合 `context: fork` 指定子代理类型 |
| `background` | `true` | 配合 `context: fork`；设为 `false` 时等待子代理结果再返回 |
| `hooks` | 无 | 按钩子事件名组织的 YAML 映射，绑定技能生命周期钩子 |
| `paths` | 无 | 激活该技能的文件 glob，逗号分隔字符串或 YAML 列表，相对主工作目录 |
| `shell` | `bash` | 动态上下文注入命令使用的 shell，取 `bash` 或 `powershell` |
| `metadata` | 无 | 自由键值 YAML 映射，Claude Code 不处理 |
| `license` | 无 | Agent Skills 规范的许可证字段，Claude Code 接受但不处理 |
| `compatibility` | 无 | Agent Skills 规范的环境要求，最长 500 字符，Claude Code 接受但不处理 |

- 在 claude.ai 上传、Skills API 与 `package_skill.py` 等 Claude Code 之外的场景，frontmatter 只允许 `name`、`description`、`license`、`compatibility`、`metadata`、`allowed-tools` 六项，出现其他字段会报错。
- `SKILL.md` 的 YAML 解析失败时技能仍会加载，但所有字段为空，技能可能无法自动触发。

## 触发与调用

| Frontmatter | 用户可调用 | 模型可调用 | 描述进入上下文 | 正文加载时机 |
|---|---|---|---|---|
| 默认 | 是 | 是 | 是 | 调用时 |
| `disable-model-invocation: true` | 是 | 否 | 否 | 用户执行 `/名称` 时 |
| `user-invocable: false` | 否 | 是 | 是 | 模型调用时 |

- 自动触发：模型根据 `name`、`description` 与 `when_to_use` 判断是否加载正文。
- 显式调用：在消息开头输入 `/技能名` 直接执行；插件技能用 `/插件名:技能名`。
- 调用命令名来源：个人与项目技能取 frontmatter `name`，缺省取目录名；`.claude/commands/` 文件取文件名；子目录冲突加相对路径前缀；插件技能加插件名前缀。

## 参数与变量替换

| 变量 | 作用 |
|---|---|
| `$ARGUMENTS` | 调用技能时传入的全部参数 |
| `$ARGUMENTS[N]`、`$N` | 第 N 个从 0 开始的参数 |
| `$name` | `arguments` 字段声明的命名位置参数 |
| `${CLAUDE_SESSION_ID}` | 当前会话 ID |
| `${CLAUDE_EFFORT}` | 当前推理强度级别 |
| `${CLAUDE_SKILL_DIR}` | 技能所在目录 |
| `${CLAUDE_PROJECT_DIR}` | 项目目录 |
| `${CLAUDE_PLUGIN_ROOT}` | 插件安装目录，仅插件技能 |
| `${CLAUDE_PLUGIN_DATA}` | 插件持久数据目录，仅插件技能 |

- 正文中的 `` !`command` `` 行或 ```` ```! ```` 代码块会在加载技能前执行命令并注入输出，即动态上下文注入；执行受 `shell` 与权限规则控制。
- `${CLAUDE_SKILL_DIR}`、`${CLAUDE_PROJECT_DIR}` 与插件路径变量会同时在技能正文和 `allowed-tools` 的 Bash 规则中替换，便于预授权随技能携带的脚本。

## 编写约定

- `description` 同时写清能力与触发条件，关键场景写在前面。
- 正文只保留执行时需要的流程、规则与检查项；长内容拆到 `references/`，避免正文过长。
- 输出格式、失败处理与边界条件写明确，避免模型猜测。
- 有副作用或需要用户掌控时机的技能设置 `disable-model-invocation: true`。
- 只供模型参考的后台知识设置 `user-invocable: false`。
- 技能正文不重复插件清单与 MCP 工具定义，直接引用工具名即可。

## 参考

- Claude Code 技能文档：<https://code.claude.com/docs/en/skills>
- Agent Skills 规范：<https://agentskills.io>
