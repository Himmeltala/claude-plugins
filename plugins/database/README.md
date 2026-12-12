# database

MySQL 与虚谷数据库命令行工具与技能，避免每次临时写连接脚本。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `database-access` | 技能 | 连接方式、命令选择、只读边界与方言注意事项 |
| `cli/db.py` | 命令 | 列出命令、查看参数 schema、执行连接管理与 SQL |
| `cli/mask.py` | 命令模块 | 查询结果按列脱敏，`--raw` 关闭 |
| `cli/db_query_shot.py` | 命令 | 把查询结果生成干净网格 HTML，供浏览器截图 |
| `cli/db_query_shot_template.html` | 模板 | 截图页样式，可直接改 |
| `tools/DbCli.jar` | JDBC 桥 | 实际建立连接、执行 SQL、归一化结果 |

## 安装

```bash
claude plugin install database@himmeltala-claude-plugins
```

项目级安装（`-s project`）与更新方式见仓库根目录的 `README.md`。

## 使用

```bash
python3 cli/db.py list
python3 cli/db.py schema query
python3 cli/db.py query --json '{"host":"127.0.0.1","port":3306,"database":"app","user":"root","passwordEnv":"DB_PASS","sql":"SELECT 1"}'
python3 cli/db.py list-connections
python3 cli/db.py query --raw --json '{"connection":"dev","sql":"SELECT phone FROM t_user LIMIT 5"}'
```

参数来源优先级：`--args-file` > `--json` > stdin。成功输出 JSON 到 stdout；`--pretty` 格式化输出。退出码 0 成功、2 参数或环境错误、1 执行错误，错误写 stderr。

## 连接方式

不要求配置文件。三种方式，按需选：

1. 直接调命令时带连接参数：`host`、`port`、`user`、`password`、`database`、`type`（`mysql`/`mariadb`/`xugu`），或 `url`。
2. `add-connection` 写入 `DB_CONFIG_FILE`，未设置时写 `~/.config/claude-database/connections.json`（目录 700、文件 600），之后用 `connection` 引用。
3. 可选：`~/.claude/settings.json` 的 `env` 写 `DB_CONNECTIONS`，或用 `DB_CONFIG_FILE` 指向 JSON 文件，作为默认连接。格式见 `skills/database-access/references/connections.md`。

密码不想出现在对话里，用 `passwordEnv` 传环境变量名。

## 命令

`list-connections`、`add-connection`、`remove-connection`、`ping`、`query`、`execute`、`list-tables`、`describe-table`、`list-schemas`

## 查询结果截图

`cli/db_query_shot.py` 只生成 HTML，不访问数据库，也不负责截图：

```bash
python3 cli/db_query_shot.py render --json '{"tab":"tb_ammo_history @scwlw20261201 (11.1.101.80:7012)","columns":["direction","stockState"],"rows":[[1,1]],"mark":0,"out":"/tmp/query.html"}'
```

一条查询一张图，干净网格，图内不写标题与说明；关键行用 `mark` 指向行号，截 `id="mark"` 元素画红框。完整规则与字段说明见 `skills/database-access/references/evidence-screenshot.md`。

## 行为

- `query` 只执行只读语句（`SELECT`、`WITH`、`VALUES`、`SHOW`、`EXPLAIN`、`DESC` 等），写语句在**执行前**被拒并提示改用 `execute`；`SELECT … FOR UPDATE`、`SHOW CREATE TABLE` 放行。返回 `writeGuard`：`sqlPrecheck` 恒为 true（SQL 预检层拦截），`driverReadOnly` 表示驱动是否确认只读（MySQL 为 true，虚谷为 false）。
- `execute` 一次只执行一条语句；检测到多条（分号后还有内容）直接拒绝。驱动对多语句会先部分执行再报错，结果不可控。结尾多余分号不算多语句。
- `execute` 返回 `statement` 区分 `ddl` / `control` / `dml`：前两类没有影响行数概念（MySQL 报 0、虚谷报 -1），统一给 `updateCount: null` 并附 `note`；`dml` 返回真实行数（0 表示没有匹配行）。执行的 SQL 警告放进 `warnings`。
- CLOB/NClob 转字符串、BLOB 转 Base64、SQLXML 与数组展开。单个 LOB 值默认最多 100000 字符/字节（`maxLobChars` 可调），超出追加截断标记。
- 结果超过 `maxRows` 时返回 `truncated: true`，按页继续取；`maxRows` 上限 5000，超出直接报错。`execute` 的 SELECT 结果同样受 `maxRows` 限制。
- `query` 与 `execute` 的结果默认按列名脱敏，匹配宽松：列名包含关键词就遮。`password`、`token`、`cookie`、`session` 一类整值换 `******`；`name`、姓名、名称、联系人留首字；手机号留首 3 尾 4；身份证留前 6 后 4；邮箱只遮本地部分、保留域名；银行卡、账户、编号、编码、单号、证件号、车牌、地址按各自规则保留局部。结果附 `maskedColumns` 与 `maskNote`。任意单元格里的密码赋值、令牌、连接串密码、Bearer/Basic、JWT、云令牌、私钥、手机号、身份证、银行卡、车牌、邮箱也按内容遮，不依赖列名。`--raw` 或 `DB_MASK_OFF=1` 取原值；`list-tables`、`describe-table` 等结构类命令不脱敏。
- 虚谷 JDBC 必须带库名（`database`），只给 host/port 时提前报明确错误；`describe-table` 对小写表名会自动按大写重试并返回 `resolvedTable`，查不到时给 `note`。
- `add-connection` 总是写入配置文件；`remove-connection` 从配置文件删除。
- 返回值归一化：时间统一 `yyyy-MM-dd HH:mm:ss[.fff]`（日期 `yyyy-MM-dd`），不受驱动原生格式影响；`describe` 里 MySQL 的裸 `"NULL"` 默认值归一为空；`list-tables` 在 MySQL 下用库名补 `schema`。
- MySQL 默认 `sslMode=PREFERRED`，优先 TLS，服务器不支持时回退明文；强制 TLS 用 `sslMode=REQUIRED`。
- 每次调用新建连接，只执行一条语句并自动提交；不跨调用保留事务，多语句原子操作不在本工具范围。
- 启动时检查 `java`、`DbCli.jar` 与 JDBC 驱动；缺 `java` 或 jar 直接退出，缺驱动在 stderr 警告。
- 长查询按 Ctrl-C 结束 CLI，同时终止对应 Java 子进程；单次调用 120 秒超时。

## 实现

- CLI：`cli/db.py`（Python，无 MCP 依赖）
- 脱敏：`cli/mask.py` 在 Python 层按列名改写结果，jar 原样输出
- JDBC 桥：`tools/DbCli.jar`
  - `tools/DbCli.java`：协议、执行、结果输出
  - `tools/Dialect.java`：方言接口（注册、默认策略）
  - `tools/MysqlDialect.java`、`tools/XuguDialect.java`：URL、元数据定位、表名候选、关键字策略
  - `tools/Support.java`：结果值归一化（LOB、数值、时间、数组）
- 执行层直接用 JDBC（`DriverManager`/`PreparedStatement`/`ResultSet`/`DatabaseMetaData`），方言只承载差异，不做 SQL 拼装
- 驱动：自动从 `~/.m2/repository` 找虚谷与 MySQL JDBC，按版本号取最新；可用 `DB_JDBC_CLASSPATH` 覆盖
- 驱动 classpath 在每次调用时计算，装新驱动无需重启任何服务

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

`DbCliTest` 不连数据库，覆盖方言注册、URL 模板、catalog/schema 定位、表名候选、关键字策略、JSON、语句解析与值归一化。CLI 入口用 `python3 -m unittest tests.db_cli_test` 验证。

真实数据库集成测试只读，不写数据；未设置 `DB_TEST_HOST` 时自动跳过：

```bash
DB_TEST_TYPE=mysql DB_TEST_HOST=127.0.0.1 DB_TEST_PORT=3306 \
DB_TEST_DATABASE=app DB_TEST_USER=user DB_TEST_PASSWORD=*** \
python3 tests/db_integration.py
```

虚谷示例：`DB_TEST_TYPE=xugu DB_TEST_DATABASE=<库名>`，端口默认 5138。
