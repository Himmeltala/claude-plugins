# database

MySQL 与虚谷数据库 MCP + Skill，避免每次临时写连接脚本。

## 安装

```bash
claude plugin install database@himmeltala-claude-plugins
```

## 连接方式

不要求配置文件。三种方式，按需选：

1. 直接调工具时带连接参数：`host`、`port`、`user`、`password`、`database`、`type`，或 `url`。
2. 会话内注册：`db_add_connection` 存内存，之后用 `connection` 引用。MCP 进程重启即失效；传 `persist: true` 写入 `DB_CONFIG_FILE`，未设置时写 `~/.config/claude-database/connections.json`（目录 700、文件 600）。
3. 可选：`~/.claude/settings.json` 的 `env` 写 `DB_CONNECTIONS`，或用 `DB_CONFIG_FILE` 指向 JSON 文件，作为默认连接。格式见 `skills/database-access/references/connections.md`。

密码不想出现在对话里，用 `passwordEnv` 传环境变量名。

## 工具

`db_list_connections`、`db_add_connection`、`db_remove_connection`、`db_ping`、`db_query`、`db_execute`、`db_list_tables`、`db_describe_table`、`db_list_schemas`

## 行为

- `db_query` 只执行返回结果集的语句（SELECT、SHOW、EXPLAIN 等）；DML/DDL 用 `db_execute`。
- 结果超过 `maxRows` 时返回 `truncated: true`，按页继续取；`maxRows` 上限 5000，超出直接报错。`db_execute` 的 SELECT 结果同样受 `maxRows` 限制。
- `db_query` 返回 `readOnlyEnforced`；为 false 时驱动未确认只读设置，只靠 `executeQuery` 拦截写入。
- MySQL 默认 `sslMode=PREFERRED`，优先 TLS，服务器不支持时回退明文；强制 TLS 用 `sslMode=REQUIRED`。
- 每次调用新建连接，只执行一条语句并自动提交；不跨调用保留事务，多语句原子操作不在本工具范围。
- 启动时检查 `java`、`DbCli.jar` 与 JDBC 驱动；缺 `java` 或 jar 直接退出，缺驱动在 stderr 警告。
- 请求串行执行；长查询可发 MCP `notifications/cancelled` 终止对应 Java 子进程。

## 实现

- MCP：`mcp/db-server.mjs`（Node，stdio）
- JDBC 桥：`tools/DbCli.jar`，源码 `tools/DbCli.java`
- 驱动：自动从 `~/.m2/repository` 找虚谷与 MySQL JDBC，按版本号取最新；可用 `DB_JDBC_CLASSPATH` 覆盖
- 驱动 classpath 在启动时计算一次，装新驱动后重启 MCP

## 构建 JDBC 桥

改 `DbCli.java` 后重建 jar：

```bash
cd plugins/database
build=$(mktemp -d)
javac -encoding UTF-8 -d "$build" tools/DbCli.java tests/DbCliTest.java
jar --create --file tools/DbCli.jar -C "$build" .
rm -rf "$build"
java -cp tools/DbCli.jar DbCliTest
```

`DbCliTest` 只测 URL 拼接、JSON 解析、值归一化，不连数据库。协议与工具入口用 `node --test tests/db-server.test.mjs` 验证。

真实数据库集成测试只读，不写数据；未设置 `DB_TEST_HOST` 时自动跳过：

```bash
DB_TEST_TYPE=mysql DB_TEST_HOST=127.0.0.1 DB_TEST_PORT=3306 \
DB_TEST_DATABASE=app DB_TEST_USER=user DB_TEST_PASSWORD=*** \
node tests/db-integration.mjs
```
