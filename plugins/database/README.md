# database

MySQL 与虚谷数据库 MCP + Skill，避免每次临时写连接脚本。

## 安装

```bash
claude plugin install database@himmeltala-claude-plugins
```

## 连接方式

不要求配置文件。三种方式，按需选：

1. 直接调工具时带连接参数：`host`、`port`、`user`、`password`、`database`、`type`（`mysql`/`mariadb`/`xugu`），或 `url`。
2. 会话内注册：`db_add_connection` 存内存，之后用 `connection` 引用。MCP 进程重启即失效；传 `persist: true` 写入 `DB_CONFIG_FILE`，未设置时写 `~/.config/claude-database/connections.json`（目录 700、文件 600）。
3. 可选：`~/.claude/settings.json` 的 `env` 写 `DB_CONNECTIONS`，或用 `DB_CONFIG_FILE` 指向 JSON 文件，作为默认连接。格式见 `skills/database-access/references/connections.md`。

密码不想出现在对话里，用 `passwordEnv` 传环境变量名。

## 工具

`db_list_connections`、`db_add_connection`、`db_remove_connection`、`db_ping`、`db_query`、`db_execute`、`db_list_tables`、`db_describe_table`、`db_list_schemas`

## 行为

- `db_query` 只执行只读语句（`SELECT`、`WITH`、`VALUES`、`SHOW`、`EXPLAIN`、`DESC` 等），写语句在**执行前**被拒并提示改用 `db_execute`；`SELECT … FOR UPDATE`、`SHOW CREATE TABLE` 放行。返回 `writeGuard`：`sqlPrecheck` 恒为 true（SQL 预检层拦截），`driverReadOnly` 表示驱动是否确认只读（MySQL 为 true，虚谷为 false）。
- `db_execute` 一次只执行一条语句；检测到多条（分号后还有内容）直接拒绝。驱动对多语句会先部分执行再报错，结果不可控。结尾多余分号不算多语句。
- `db_execute` 返回 `statement` 区分 `ddl` / `control` / `dml`：前两类没有影响行数概念（MySQL 报 0、虚谷报 -1），统一给 `updateCount: null` 并附 `note`；`dml` 返回真实行数（0 表示没有匹配行）。执行的 SQL 警告放进 `warnings`。
- CLOB/NClob 转字符串、BLOB 转 Base64、SQLXML 与数组展开。单个 LOB 值默认最多 100000 字符/字节（`maxLobChars` 可调），超出追加截断标记。
- 结果超过 `maxRows` 时返回 `truncated: true`，按页继续取；`maxRows` 上限 5000，超出直接报错。`db_execute` 的 SELECT 结果同样受 `maxRows` 限制。
- 虚谷 JDBC 必须带库名（`database`），只给 host/port 时提前报明确错误；`db_describe_table` 对小写表名会自动按大写重试并返回 `resolvedTable`，查不到时给 `note`。
- `db_remove_connection` 默认只删内存；`persist: true` 连配置文件一起删。
- 返回值归一化：时间统一 `yyyy-MM-dd HH:mm:ss[.fff]`（日期 `yyyy-MM-dd`），不受驱动原生格式影响；`describe` 里 MySQL 的裸 `"NULL"` 默认值归一为空；`list_tables` 在 MySQL 下用库名补 `schema`。
- MySQL 默认 `sslMode=PREFERRED`，优先 TLS，服务器不支持时回退明文；强制 TLS 用 `sslMode=REQUIRED`。
- 每次调用新建连接，只执行一条语句并自动提交；不跨调用保留事务，多语句原子操作不在本工具范围。
- 启动时检查 `java`、`DbCli.jar` 与 JDBC 驱动；缺 `java` 或 jar 直接退出，缺驱动在 stderr 警告。
- 请求串行执行；长查询可发 MCP `notifications/cancelled` 终止对应 Java 子进程。

## 实现

- MCP：`mcp/db-server.mjs`（Node，stdio）
- JDBC 桥：`tools/DbCli.jar`
  - `tools/DbCli.java`：协议、执行、结果输出
  - `tools/Dialect.java`：方言接口（注册、默认策略）
  - `tools/MysqlDialect.java`、`tools/XuguDialect.java`：URL、元数据定位、表名候选、关键字策略
  - `tools/Support.java`：结果值归一化（LOB、数值、时间、数组）
- 执行层直接用 JDBC（`DriverManager`/`PreparedStatement`/`ResultSet`/`DatabaseMetaData`），方言只承载差异，不做 SQL 拼装
- 驱动：自动从 `~/.m2/repository` 找虚谷与 MySQL JDBC，按版本号取最新；可用 `DB_JDBC_CLASSPATH` 覆盖
- 驱动 classpath 在启动时计算一次，装新驱动后重启 MCP

新增数据库类型：实现 `Dialect` 并在 `Dialect.of` 注册；执行逻辑无需改动。

## 构建 JDBC 桥

改 `tools/` 下任一源文件后重建 jar：

```bash
cd plugins/database
build=$(mktemp -d)
javac -encoding UTF-8 -d "$build" tools/*.java tests/DbCliTest.java
jar --create --file tools/DbCli.jar -C "$build" .
rm -rf "$build"
java -cp tools/DbCli.jar DbCliTest
```

`DbCliTest` 不连数据库，覆盖方言注册、URL 模板、catalog/schema 定位、表名候选、关键字策略、JSON、语句解析与值归一化。协议与工具入口用 `node --test tests/db-server.test.mjs` 验证。

真实数据库集成测试只读，不写数据；未设置 `DB_TEST_HOST` 时自动跳过：

```bash
DB_TEST_TYPE=mysql DB_TEST_HOST=127.0.0.1 DB_TEST_PORT=3306 \
DB_TEST_DATABASE=app DB_TEST_USER=user DB_TEST_PASSWORD=*** \
node tests/db-integration.mjs
```

虚谷示例：`DB_TEST_TYPE=xugu DB_TEST_DATABASE=<库名>`，端口默认 5138。
