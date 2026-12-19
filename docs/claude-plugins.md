# Claude 插件定义

## 是什么

Claude Code 插件（Plugin）是一个目录，把技能、子代理、钩子、MCP 服务器等组件作为一个整体安装与加载。多数插件来自插件市场，市场是列出插件与其获取地址的目录清单；插件也可以从本地目录直接加载。需要把多项技能、子代理、钩子或 MCP 服务器作为一个单元分发、安装与更新时，使用插件。

## 目录结构

插件根目录包含 `.claude-plugin/plugin.json`，其他组件放在插件根目录，不放进 `.claude-plugin/`。

```text
plugin-name/
├── .claude-plugin/
│   └── plugin.json
├── skills/
│   └── skill-name/
│       └── SKILL.md
├── commands/
│   └── command-name.md
├── agents/
│   └── agent-name.md
├── hooks/
│   └── hooks.json
├── .mcp.json
├── .lsp.json
└── README.md
```

标准目录由 Claude Code 自动发现；清单可以不写。清单里的组件路径字段可以指向默认目录之外，也可以内联定义组件。

| 组件 | 默认位置 | 说明 |
|---|---|---|
| 清单 | `.claude-plugin/plugin.json` | 可选；没有清单时按标准目录加载 |
| 技能 | `skills/` | 每个技能一个 `<name>/SKILL.md`；没有 `skills/` 且没有 `skills` 字段时，根目录 `SKILL.md` 作为单个技能加载 |
| 命令 | `commands/` | 扁平 Markdown 文件；旧格式，新插件优先用技能 |
| 子代理 | `agents/` | Markdown 文件；子目录会成为名称的一部分 |
| 钩子 | `hooks/hooks.json` | 顶层包含 `hooks` 键 |
| MCP 服务器 | `.mcp.json` | 与项目级 `.mcp.json` 结构一致 |
| LSP 服务器 | `.lsp.json` | 语言服务器配置 |
| 输出样式 | `output-styles/` | Markdown 文件 |
| 工作流 | `workflows/` | `.js` 文件 |
| 主题 | `themes/` | JSON 文件 |
| 监视器 | `monitors/monitors.json` | 监视器数组 |
| 可执行文件 | `bin/` | 插件启用时加入 Bash 工具的 `PATH` |

- 插件根目录的 `CLAUDE.md` 不会作为上下文加载，`claude plugin validate` 会告警；需要加载的指令写进技能。
- 组件路径相对插件根目录，必须用 `./` 开头，必须位于插件根目录内且真实存在；`skills` 额外接受 `"."`，`mcpServers` 额外接受 `https://` 打包文件地址。

## 清单文件

清单文件是 `.claude-plugin/plugin.json`，可以省略。省略时，插件名取自市场条目；用 `--plugin-dir` 直接加载时取目录名。清单存在时，`name` 是唯一必填字段。

### 必填字段

| 字段 | 说明 |
|---|---|
| `name` | 插件标识，使用 kebab-case，不能包含空格、`@`、`:`、路径分隔符、控制字符或双向文本字符；所有组件按 `<插件名>:<组件名>` 加命名空间；不能冒用 Anthropic 官方名称 |

### 常用元数据字段

| 字段 | 说明 |
|---|---|
| `displayName` | 界面显示的插件名，可含空格与大小写 |
| `version` | 版本字符串；设置后固定在当前版本，直到修改该字段 |
| `description` | 插件用途说明 |
| `author` | 作者对象，`name` 必填，可选 `email`、`url` |
| `homepage` | 文档地址，必须能解析为 URL |
| `repository` | 源码仓库地址 |
| `license` | SPDX 许可证标识，如 `MIT` |
| `keywords` | 检索关键词数组 |
| `icon`、`documentationUrl`、`supportUrl`、`privacyPolicyUrl`、`termsOfServiceUrl` | Anthropic 目录展示字段，运行时忽略 |
| `defaultEnabled` | 未显式设置时是否默认启用，默认 `true` |
| `engines` | 支持的 Claude Code 版本范围，例如 `{ "claude-code": ">=2.1.400" }` |
| `dependencies` | 依赖的其他插件，条目为 `"name"`、`"name@marketplace"` 或含 `name`、`marketplace`、`version` 的对象 |
| `network` | 插件访问的主机列表，例如 `{ "hosts": ["api.example.com"] }` |
| `metadata` | 自由数据对象，Claude Code 不读取 |
| `userConfig` | 启用插件时向用户询问的配置项 |
| `channels` | 插件提供的消息通道，每项绑定到一个 MCP 服务器 |

### 组件路径字段

| 字段 | 接受形式 | 与默认目录关系 |
|---|---|---|
| `skills` | 路径或路径数组，目录 | 追加到默认 `skills/` 扫描 |
| `commands` | 路径、路径数组或命令对象映射 | 替换默认 `commands/` 扫描 |
| `agents` | `.md` 文件路径或路径数组，不接受目录 | 替换默认 `agents/` 扫描 |
| `hooks` | `.json` 路径、内联对象或混合数组 | 与 `hooks/hooks.json` 合并 |
| `mcpServers` | `.json` 路径、`.mcpb`/`.dxt` 路径、`https://` 打包地址、内联映射或混合数组 | 先加载根目录 `.mcp.json`，再合并声明，同名后者覆盖前者 |
| `lspServers` | `.json` 路径、内联映射或混合数组 | 与 `.lsp.json` 合并 |
| `outputStyles` | 路径或路径数组 | 替换默认 `output-styles/` 扫描 |
| `workflows` | 路径或路径数组 | 替换默认 `workflows/` 扫描 |
| `experimental.themes` | 路径或路径数组 | 替换默认 `themes/` 扫描 |
| `experimental.monitors` | `.json` 路径或内联数组 | 默认 `monitors/monitors.json` |
| `experimental.evals` | 路径 | 自定义插件评测目录 |

- 未知顶层字段会被剥离，`claude plugin validate` 报告警告；`userConfig`、`channels`、`lspServers`、`monitors` 内的未知字段会导致校验失败。
- `userConfig` 每项是严格对象，必填 `type`（`string`、`number`、`boolean`、`directory`、`file`）与 `title`，并需要 `description`；可选 `required`、`default`、`options`、`multiple`、`sensitive`、`min`、`max`。

### 路径变量

| 变量 | 解析结果 | 用途 |
|---|---|---|
| `${CLAUDE_PLUGIN_ROOT}` | 插件安装目录绝对路径 | 插件随包携带的脚本、二进制与配置 |
| `${CLAUDE_PLUGIN_DATA}` | `~/.claude/plugins/data/<id>/` | 跨插件更新保留的依赖、缓存与生成文件 |
| `${CLAUDE_PROJECT_DIR}` | 项目根目录 | 项目内脚本与配置 |

这些变量在钩子命令、MCP 配置、LSP 配置、技能与子代理正文的指定字段中替换，不会注入主会话的 Bash 工具环境。`${user_config.KEY}` 可在 MCP、LSP、exec 形式钩子参数与技能内容中引用；shell 形式钩子、监视器命令与 MCP `headersHelper` 不接受该变量。

## 插件市场

插件市场是包含 `.claude-plugin/marketplace.json` 的目录或仓库。清单必填 `name`、`owner`（含 `name`）与 `plugins` 数组；每个插件条目必填 `name` 与 `source`。

```json
{
  "name": "marketplace-name",
  "owner": {
    "name": "owner"
  },
  "plugins": [
    {
      "name": "plugin-name",
      "source": "./plugins/plugin-name",
      "description": "插件用途",
      "category": "automation",
      "keywords": ["browser", "mcp"]
    }
  ]
}
```

- 相对路径 `source` 从市场根目录算起，必须用 `./` 开头且不能包含 `..`。
- 仓库内插件也可以使用 `github`、`git-subdir`、`url`、`npm`、`archive`、`command` 等来源对象。
- 条目 `name` 与插件清单 `name` 应保持一致；条目名是安装标识 `<name>@<marketplace>`，清单名是组件命名空间前缀。
- 条目 `strict` 默认为 `true`：清单存在时，条目里的组件字段追加到清单；`strict: false` 时条目与清单同时声明组件字段会导致加载失败。
- 清单的 `version` 覆盖条目的 `version`；条目的 `defaultEnabled` 与展示字段覆盖清单。

## 安装与校验

```bash
claude plugin marketplace add <仓库或地址>
claude plugin install <插件名>@<市场名>
claude plugin install <插件名>@<市场名> --scope project
claude plugin install <插件名>@<市场名> --scope local
claude plugin validate <插件目录>
claude plugin marketplace update <市场名>
claude plugin update <插件名>@<市场名>
claude --plugin-dir <插件目录>
```

- 安装作用域分 `user`（默认，当前用户所有项目）、`project`（写入项目 `.claude/settings.json`，团队成员各自安装）、`local`（仅当前用户在当前项目）；本地设置覆盖项目设置，项目设置覆盖用户设置。
- 插件安装后缓存到 `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`，源码修改后需要重新安装或更新，重启会话生效。
- `claude plugin validate` 校验清单、组件路径与 MCP 配置；加 `--strict` 把警告视为失败。

## 组件约定

| 组件 | 约定 |
|---|---|
| 技能 | 放在 `skills/<技能名>/SKILL.md`；调用名是 `/插件名:技能名` |
| 命令 | 放在 `commands/`；调用名带插件前缀，如 `/插件名:命令名` |
| 子代理 | 放在 `agents/`；名称为 `插件名:代理名`，子目录用冒号连接 |
| 钩子 | 放在 `hooks/hooks.json`，插件加载后即生效，不依赖技能是否被调用 |
| MCP | 放在 `.mcp.json` 或清单 `mcpServers`；服务器名 `plugin:<插件名>:<服务器名>`，工具名 `mcp__plugin_<插件名>_<服务器名>__<工具名>` |
| 可执行文件 | 放在 `bin/`；启用时加入 Bash `PATH` |

- 插件启用后，模型可自动调用的技能与子代理的名称和描述会进入每轮上下文；完整正文只在调用时加载。
- 插件内引用自身文件使用 `${CLAUDE_PLUGIN_ROOT}`，不写安装绝对路径。
- Claude 插件目录只放 Claude 清单与组件，不混入其他运行时的打包文件。

## 参考

- Claude Code 插件概览：<https://code.claude.com/docs/en/plugins>
- 插件清单参考：<https://code.claude.com/docs/en/plugins/manifest-reference>
- 插件组件参考：<https://code.claude.com/docs/en/plugins/components>
- 插件市场参考：<https://code.claude.com/docs/en/plugins/marketplace-reference>
