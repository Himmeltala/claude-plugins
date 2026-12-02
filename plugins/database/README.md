# database

MySQL 与虚谷数据库 MCP + Skill，避免每次临时写连接脚本。

## 安装

```
/plugin install database@himmeltala-claude-plugins
```

## 连接方式

不要求配置文件。三种方式，按需选：

1. 直接调工具时带连接参数：`host`、`port`、`user`、`password`、`database`、`type`，或 `url`。
2. 会话内注册：`db_add_connection` 存内存，之后用 `connection` 引用。MCP 进程重启即失效。
3. 可选：`~/.claude/settings.json` 的 `env` 写 `DB_CONNECTIONS`，或用 `DB_CONFIG_FILE` 指向 JSON 文件，作为默认连接。格式见 `skills/database-access/references/connections.md`。

密码不想出现在对话里，用 `passwordEnv` 传环境变量名。

## 工具

`db_list_connections`、`db_add_connection`、`db_remove_connection`、`db_ping`、`db_query`、`db_execute`、`db_list_tables`、`db_describe_table`、`db_list_schemas`

## 实现

- MCP：`mcp/db-server.mjs`（Node，stdio）
- JDBC 桥：`tools/DbCli.jar`，源码 `tools/DbCli.java`
- 驱动：自动从 `~/.m2/repository` 找虚谷与 MySQL JDBC；可用 `DB_JDBC_CLASSPATH` 覆盖
