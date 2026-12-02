# MySQL 与虚谷差异

| 项 | MySQL | 虚谷（类 Oracle） |
|---|---|---|
| 分页 | `LIMIT n OFFSET m` | `ROWNUM` / `TOP` / 窗口函数，按版本确认 |
| 空值 | `IFNULL(a,b)`、`COALESCE` | `NVL(a,b)`、`COALESCE` |
| 字符串拼接 | `CONCAT(a,b)` | `a || b`、`CONCAT` |
| 当前时间 | `NOW()`、`CURDATE()` | `SYSDATE`、`CURRENT_DATE` |
| 日期格式化 | `DATE_FORMAT(d,'%Y-%m-%d')` | `TO_CHAR(d,'YYYY-MM-DD')` |
| 标识符 | 默认大小写不敏感 | 未加引号通常转大写；建表/查询注意大小写 |
| schema | 库即 schema | 独立 schema，表名常带 schema 前缀 |
| 自增 | `AUTO_INCREMENT` | 序列或 `IDENTITY`，按版本 |
| 批量 | `INSERT ... VALUES (...),(...)` | 多值插入支持有限，逐条或 `INSERT ALL` |

## 建议

- 写 SQL 前先确认目标库类型，不默认 MySQL
- 表名、字段名从 `db_describe_table` 取实际大小写
- 分页、日期函数先在目标库跑 `SELECT` 验证
- DDL 前备份或确认可回滚；虚谷改结构注意依赖对象
- 大批量写入用事务/批处理，避免逐条往返
