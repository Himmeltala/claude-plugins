# Claude MCP 定义

## 是什么

MCP（Model Context Protocol）是连接 AI 应用与外部工具、数据源的开放标准。Claude Code 作为 MCP 客户端连接 MCP 服务器，服务器向 Claude Code 提供工具、数据与外部系统操作能力。连接后，模型可以直接读取和操作外部系统，不必由用户复制粘贴内容。

## 传输方式

| 类型 | 用途 | 配置要点 |
|---|---|---|
| `stdio` | 本机子进程服务器 | 配置 `command`，可选 `args`、`env`；条目没有 `type` 时按 `stdio` 读取 |
| `http` | 远程 HTTP 服务，官方推荐 | 配置 `type: "http"` 与 `url`，可选 `headers`、`headersHelper`；`streamable-http` 是 `http` 的别名 |
| `sse` | 旧版 Server-Sent Events 服务 | 已弃用；新版本先尝试 HTTP，服务器不接受时自动切换 SSE |
| `ws` | WebSocket 服务 | 配置 `type: "ws"` 与 `url`，只能通过 JSON 配置或 `claude mcp add-json` 添加 |

- 条目带 `url` 但缺少 `type` 属于配置错误；Claude Code 跳过该服务器并提示补 `http`、`sse` 或 `ws`。
- `http`、`sse`、`ws` 支持静态 `headers`，也可以用 `headersHelper` 在每次连接时动态生成请求头。
- 单个服务器可以用 `timeout` 设置工具调用超时毫秒数，用 `alwaysLoad` 控制是否参与工具搜索延迟加载。

## 作用域

| 作用域 | 存储位置 | 适用范围 | 团队共享 |
|---|---|---|---|
| `local` | `~/.claude.json` 中当前项目的条目 | 当前项目，仅本人可见，默认作用域 | 否 |
| `project` | 项目根目录 `.mcp.json` | 当前项目 | 是，随仓库提交 |
| `user` | `~/.claude.json` | 当前用户的所有项目 | 否 |

同名服务器出现在多个来源时，只使用优先级最高的一份配置，字段不跨来源合并。优先级依次为 `local`、`project`、`user`、插件提供的服务器、claude.ai 连接器；管理配置 `managedMcpServers` 高于全部来源。`claude -p`、Agent SDK 与 VS Code 会话中，连接器高于插件服务器。

项目级 `.mcp.json` 服务器在交互会话中需要用户批准后才会连接；运行 `claude mcp reset-project-choices` 可以重置批准记录。非交互会话会直接加载，可以用 `disabledMcpjsonServers` 或 `--strict-mcp-config` 排除。

## 配置格式

项目级 `.mcp.json`：

```json
{
  "mcpServers": {
    "local-tools": {
      "type": "stdio",
      "command": "node",
      "args": ["./server.mjs"],
      "env": {
        "API_KEY": "${API_KEY}"
      }
    },
    "remote-tools": {
      "type": "http",
      "url": "${API_BASE_URL:-https://api.example.com}/mcp",
      "headers": {
        "Authorization": "Bearer ${API_KEY}"
      }
    }
  }
}
```

- `command`、`args`、`env`、`url`、`headers` 支持 `${VAR}` 与 `${VAR:-默认值}` 展开。
- 变量未设置且没有默认值时，配置仍然加载，输出警告并保留未展开的文本。
- 变量设为空字符串时视为已设置，`${VAR:-默认值}` 展开为空字符串，不回退到默认值。
- 远程服务器的 `url` 与 `headers` 中，Claude Code 自身凭据、云厂商凭据、代理与 npm 令牌等敏感变量按空值读取，默认值也会忽略；需要传给远程服务器时，先复制到自定义名称的变量。
- `CLAUDE_PROJECT_DIR` 在 stdio 服务器进程中设置，但不在 Claude Code 自身环境中；在 `.mcp.json` 的 `command` 或 `args` 中引用时需要写 `${CLAUDE_PROJECT_DIR:-.}`。

常用命令：

```bash
claude mcp add --transport http remote-tools https://example.com/mcp
claude mcp add --transport stdio --env KEY=VALUE local-tools -- node server.mjs
claude mcp add --transport http shared-server --scope project https://example.com/mcp
claude mcp add-json socket-server '{"type":"ws","url":"wss://example.com/socket"}'
claude mcp list
claude mcp get <名称>
claude mcp remove <名称>
```

stdio 服务器的 `--` 用于分隔 Claude Code 选项与启动命令，`--` 后的参数原样传给服务器。`--env` 后面如果紧跟服务器名，会被当作环境变量对解析，所以要在 `--env` 与服务器名之间放 `--transport stdio` 等其他选项。

## 插件提供的 MCP 服务器

- 插件在根目录 `.mcp.json` 定义服务器，或在 `plugin.json` 的 `mcpServers` 字段内联配置、引用 JSON 文件或引用 `.mcpb`/`.dxt` 打包文件。
- 插件启用时，Claude Code 自动连接插件服务器；插件停用时断开；可以用 `/mcp` 单独关闭某个插件服务器，不必卸载插件。
- 插件服务器在 `/mcp` 中注册为 `plugin:<插件名>:<服务器名>`。
- 插件服务器工具的全名是 `mcp__plugin_<插件名>_<服务器名>__<工具名>`，插件名与服务器名中除字母、数字、下划线、连字符外的字符替换为下划线。权限规则、技能 `allowed-tools`、子代理 `tools` 与钩子匹配器都要写全名。
- 非插件服务器工具全名为 `mcp__<服务器名>__<工具名>`。
- 插件内路径变量 `${CLAUDE_PLUGIN_ROOT}`、`${CLAUDE_PLUGIN_DATA}`、`${CLAUDE_PROJECT_DIR}` 在 stdio 的 `command`、`args`、`env` 与远程的 `url`、`headers`、`headersHelper` 中替换。

插件根目录 `.mcp.json` 示例：

```json
{
  "mcpServers": {
    "db": {
      "command": "node",
      "args": ["${CLAUDE_PLUGIN_ROOT}/server.js"]
    }
  }
}
```

## 协议要求

MCP 使用 JSON-RPC 2.0，stdio 传输按行分隔 JSON 消息。标准输出只写协议消息，日志写标准错误。

| 方法 | 方向 | 作用 |
|---|---|---|
| `initialize` | 客户端请求 | 协商协议版本、能力与 `serverInfo` |
| `notifications/initialized` | 客户端通知 | 表示初始化完成，服务端不回复 |
| `tools/list` | 客户端请求 | 返回工具名、描述与 `inputSchema` |
| `tools/call` | 客户端请求 | 按工具名与参数执行，返回工具结果 |
| `ping` | 客户端请求 | 健康检查，返回空对象 |

- 协议错误按 JSON-RPC 错误返回：解析失败 `-32700`，非法请求 `-32600`，未知方法 `-32601`，参数不合法或未知工具 `-32602`，内部错误 `-32603`。
- 工具执行失败属于工具结果，返回 `isError: true` 与 `content` 中的错误文本，不中断服务。
- 工具结果包含 `content` 数组，元素为 `{ type: "text", text: "..." }`，失败时附带 `isError: true`。
- 工具名只含字母、数字、下划线与连字符，长度不超过 64；`inputSchema` 是参数 JSON Schema 对象。
- 客户端关闭 stdio 服务器时：Linux 与 macOS 先发送 `SIGINT`，100 毫秒后仍未退出再发送 `SIGTERM`，再过 400 毫秒发送 `SIGKILL`；Windows 先关闭标准输入，300 毫秒后仍未退出则结束进程树。服务器应处理信号并尽快退出，释放浏览器、子进程等资源。

## 参考

- Claude Code MCP 文档：<https://code.claude.com/docs/en/mcp>
- MCP 规范：<https://modelcontextprotocol.io/specification>
