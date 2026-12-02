---
name: database-access
description: 通过 database MCP 连接 MySQL 或虚谷数据库，执行查询、建表、改表、DDL/DML，查看表、字段与 schema。用户要求查库、建表、看表结构、连数据库时使用。
---

# 数据库访问

MCP 服务名 `db`，工具前缀 `db_`。连接信息随调用传，不依赖配置文件。

## 连接

数据库执行类工具（`db_ping`、`db_query`、`db_execute`、`db_list_tables`、`db_describe_table`、`db_list_schemas`）接受这些参数。`db_add_connection` 直接给连接参数，`db_list_connections` 与 `db_remove_connection` 不用连接参数。

- `connection`：已注册连接名（可选）
- `type`：`mysql` 或 `xugu`，默认 `mysql`
- `host`、`port`、`database`、`user`、`password`
- `url`：完整 JDBC URL，优先于 host/port
- `passwordEnv`：从环境变量读密码，避免明文进对话

三种用法：

1. 每次调用直接带库信息，什么都不用准备。
2. 先 `db_add_connection` 注册到内存，再按 `connection` 名引用；会话重启失效。传 `persist: true` 写入 `DB_CONFIG_FILE`，未设置时写 `~/.config/claude-database/connections.json`。
3. 可选默认连接：`~/.claude/settings.json` 的 `env` 写 `DB_CONNECTIONS`，或 `DB_CONFIG_FILE` 指向 JSON。格式见 `references/connections.md`。

## 工具

| 工具 | 用途 |
|---|---|
| `db_list_connections` | 列出连接（不含密码） |
| `db_add_connection` | 注册连接；`persist: true` 写入配置文件 |
| `db_remove_connection` | 移除内存中的连接 |
| `db_ping` | 测连接、看产品与版本 |
| `db_query` | 只执行返回结果集的语句（SELECT、SHOW、EXPLAIN 等），默认最多 200 行 |
| `db_execute` | DDL/DML，单条语句自动提交；SELECT 也返回结果集，同样受 `maxRows` 限制 |
| `db_list_tables` | 表与视图 |
| `db_describe_table` | 字段、类型、长度、可空、默认值 |
| `db_list_schemas` | schema 列表；MySQL 返回库名 |

## 使用顺序

1. 有注册名时 `db_list_connections` 确认；直连可跳过
2. `db_ping` 确认可用
3. 只读优先：`db_query` / `db_list_tables` / `db_describe_table`
4. 写操作前先 `SELECT` 确认影响范围；`db_execute` 执行 DDL/DML
5. 大表查询带 `WHERE` 与 `maxRows`，不要全表拉取
6. 返回 `truncated: true` 表示还有未取完的行，按 `maxRows` 分页继续；`maxRows` 上限 5000
7. `readOnlyEnforced: false` 表示驱动未确认只读设置，此时只靠 `executeQuery` 拦截写入

`db_query` 不接受 DML/DDL，写入统一走 `db_execute`。每次调用新建连接，只执行一条语句并自动提交；不跨调用保留事务，多语句原子操作不在本工具范围。

## 安全

- 改数据、删表、改结构前，把 SQL 和影响范围告诉用户，确认后执行
- 不把密码写进代码、脚本或提交记录
- 明文 `password` 会进入会话记录；能选时用 `passwordEnv`
- 生产库优先只读；不确定连接时先 `db_ping` 看版本
- SQL 方言先确认 MySQL 还是虚谷，分页、日期、空值函数不同，见 `references/dialects.md`
