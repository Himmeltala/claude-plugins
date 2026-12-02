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

## 行为

- `db_query` 只执行返回结果集的语句（SELECT、SHOW、EXPLAIN 等）；DML/DDL 用 `db_execute`。
- 结果超过 `maxRows` 时返回 `truncated: true`，按页继续取。
- MySQL 默认 `sslMode=PREFERRED`，优先 TLS，服务器不支持时回退明文；强制 TLS 用 `sslMode=REQUIRED`。
- `db_execute` 每次一条语句，自动提交；需要事务时在 SQL 内显式控制。
- 启动时检查 `java`、`DbCli.jar` 与 JDBC 驱动；缺 `java` 或 jar 直接退出，缺驱动在 stderr 警告。

## 实现

- MCP：`mcp/db-server.mjs`（Node，stdio）
- JDBC 桥：`tools/DbCli.jar`，源码 `tools/DbCli.java`
- 驱动：自动从 `~/.m2/repository` 找虚谷与 MySQL JDBC，按版本号取最新；可用 `DB_JDBC_CLASSPATH` 覆盖
- 驱动 classpath 在启动时计算一次，装新驱动后重启 MCP

## 构建 JDBC 桥

改 `DbCli.java` 后重建 jar：

```bash
cd plugins/database
javac -encoding UTF-8 -d /tmp/dbcli-build tools/DbCli.java
jar --create --file tools/DbCli.jar -C /tmp/dbcli-build .
```
