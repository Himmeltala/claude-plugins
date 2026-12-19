---
name: database-access
description: 通过命令行工具连接 MySQL 或虚谷数据库，执行查询、建表、改表、DDL/DML，查看表、字段与 schema。用户要求查库、建表、看表结构、连数据库时使用。
---

# 数据库访问

用本插件 `cli/db.py` 访问数据库。连接信息随调用传，不依赖内存状态；每次调用新建连接，只执行一条语句并自动提交。

## 调用方式

脚本在 `${CLAUDE_PLUGIN_ROOT}/cli/db.py`。

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/cli/db.py list
python3 ${CLAUDE_PLUGIN_ROOT}/cli/db.py schema query
python3 ${CLAUDE_PLUGIN_ROOT}/cli/db.py query --json '{"host":"127.0.0.1","port":3306,"database":"app","user":"root","passwordEnv":"DB_PASS","sql":"SELECT 1"}'
```

参数用 `--json '<JSON>'`、`--args-file <文件>`，或不传时从 stdin 读。成功写 JSON 到 stdout；`--pretty` 格式化输出。退出码 0 成功、2 参数或环境错误、1 执行错误，错误写 stderr。

## 连接

执行类命令（`ping`、`query`、`execute`、`list-tables`、`describe-table`、`list-schemas`）接受这些参数。`add-connection` 直接给连接参数，`list-connections` 与 `remove-connection` 不用连接参数。

- `connection`：已注册连接名（可选）
- `type`：`mysql`（含 `mariadb`）或 `xugu`，默认 `mysql`
- `host`、`port`、`database`、`user`、`password`
- `url`：完整 JDBC URL，优先于 host/port
- `passwordEnv`：从环境变量读密码，避免明文进对话

虚谷必须给 `database`（库名），只给 host/port 会直接报错：虚谷 JDBC 不接受无库名的 URL。

三种用法：

1. 每次调用直接带库信息，什么都不用准备。
2. 先 `add-connection` 写入配置文件，再按 `connection` 名引用。默认写 `DB_CONFIG_FILE`，未设置时写 `~/.config/claude-database/connections.json`（目录 700、文件 600）。
3. 可选默认连接：`~/.claude/settings.json` 的 `env` 写 `DB_CONNECTIONS`，或 `DB_CONFIG_FILE` 指向 JSON。格式见 `references/connections.md`。

## 命令

| 命令 | 用途 |
|---|---|
| `list-connections` | 列出连接（不含密码） |
| `add-connection` | 注册连接并写入配置文件 |
| `remove-connection` | 从配置文件删除连接 |
| `ping` | 测连接、看产品与版本 |
| `query` | 只读查询（SELECT/WITH/SHOW/EXPLAIN 等），写语句在执行前被拒；默认最多 200 行 |
| `execute` | 单条 DDL/DML，自动提交；SELECT 也返回结果集，同样受 `maxRows` 限制 |
| `list-tables` | 表与视图，附 `count` |
| `describe-table` | 字段、类型、长度、可空、默认值；查不到时给 `note` |
| `list-schemas` | schema 列表；MySQL 返回库名 |

## 使用顺序

1. 有注册名时 `list-connections` 确认；直连可跳过。
2. `ping` 确认可用。
3. 只读优先：`query` / `list-tables` / `describe-table`。
4. 写操作前先 `SELECT` 确认影响范围；`execute` 执行 DDL/DML。
5. 大表查询带 `WHERE` 与 `maxRows`，不要全表拉取。
6. 返回 `truncated: true` 表示还有未取完的行，按 `maxRows` 分页继续；`maxRows` 上限 5000。
7. LOB 列默认最多返回 100000 字符/字节，超出有截断标记；需要更多用 `maxLobChars`。
8. 返回的时间是 `yyyy-MM-dd HH:mm:ss[.fff]`、日期是 `yyyy-MM-dd`，两个库格式一致，可直接比较或入库。
9. 结果默认脱敏；看 `maskedColumns` 判断哪些列不是原值，确需原值再加 `--raw`。

## 结果脱敏

`query` 与 `execute` 的查询结果默认脱敏，不返回全明文。列名包含关键词就遮，短词 `no`、`num`、`sn`、`seq` 按整段匹配，避免 `notes` 这类误伤。

| 列名关键词 | 脱敏方式 |
|---|---|
| `password`、`passwd`、`pwd`、`pass`、`secret`、`token`、`cookie`、`session`、`signature`、`salt`、`credential`、`authorization`、`api_key`、`private_key`、`csrf`、`jwt` | 整值换 `******` |
| `name`、姓名、名称、联系人、用户名、昵称 | 留首字，如 `张**` |
| `phone`、`mobile`、`tel`、`fax`、手机、电话 | 留首 3 尾 4，如 `138****5678` |
| `email`、`mail`、邮箱 | 留本地首字符与域名，如 `z***@example.com` |
| `id_card`、`idno`、`cert_no`、identity、身份证、证件号 | 留前 6 后 4 |
| `bank`、`card`、`account`、银行卡、卡号、账户 | 留尾 4 |
| `passport`、`license`、`plate`、`ssn`、护照、车牌、驾照、社保 | 留尾 4 |
| `code`、`serial`、`number`、`no`、`num`、`sn`、`seq`、编号、编码、代码、单号、工号、学号、流水号 | 留尾 2 |
| `address`、`addr`、地址、住址 | 留前 6 字，后接 `***`；不足 6 字时留首字 |

- 结果里的 `maskedColumns` 列出被遮的列，`maskNote` 说明可以取原值。
- 列名之外还做值级扫描：任意单元格里的密码赋值、令牌、连接串密码、Bearer/Basic、JWT、云令牌、私钥、手机号、身份证、银行卡、车牌、邮箱、IP 与 MAC 都遮，不依赖列名。
- 宽松匹配会误伤 `status_code`、`product_name`、`token_count` 这类列；`id`、`create_time` 不遮。
- 需要原值比对或排查时加 `--raw`，或设 `DB_MASK_OFF=1`；原值不要写进文档、截图或提交记录。
- `list-tables`、`describe-table`、`list-schemas` 等结构类命令不脱敏。

## 查询结果截图（证据）

把查询结果截图发给别人（缺陷评论、测试记录、文档）时：一条查询一张图，干净网格，不要图内标题/说明，不要把多个查询拼在一起。标注是在干净截图上用红框圈关键行，截图目标 `id="mark"`，不编号、不写字，不是往页面里写文字。生成器与模板见 `references/evidence-screenshot.md`。

## 只读与安全边界

- `query` 在 SQL 预检层拦截写语句（INSERT/UPDATE/DELETE/DDL 及 `SELECT INTO` 等），放进 `query` 会直接报错，不会执行。
- 返回 `writeGuard`：`sqlPrecheck` 恒为 true，拦截发生在 SQL 预检层；`driverReadOnly` 反映驱动是否确认只读（MySQL true、虚谷 false）。**不要**只依赖 `driverReadOnly`，虚谷历史上会先执行语句再抛空指针，写操作真的会落库。
- `execute` 一次只接受一条语句；多条会被拒绝，因为驱动会先部分执行再报错。
- `execute` 返回 `statement`：`ddl`/`control` 的 `updateCount` 是 null（驱动报 0 或 -1，已统一），用 `list-tables` / `describe-table` 复核，不要当作失败；`dml` 的 `updateCount` 是真实行数，0 表示没有匹配行。
- 查不到表结构先确认大小写：虚谷对象名默认大写，工具会自动按大写重试并返回 `resolvedTable`；仍为空再看 `note`。

## 安全

- 改数据、删表、改结构前，把 SQL 和影响范围告诉用户，确认后执行。
- 不把密码写进代码、脚本或提交记录。
- 默认脱敏只挡对话里的明文，不是数据库权限控制；`--raw` 仍能取原值，用前说明用途。
- 明文 `password` 会进入会话记录；能选时用 `passwordEnv`。
- 生产库优先只读；不确定连接时先 `ping` 看版本。
- SQL 方言先确认 MySQL 还是虚谷，分页、日期、空值函数不同，见 `references/dialects.md`。
