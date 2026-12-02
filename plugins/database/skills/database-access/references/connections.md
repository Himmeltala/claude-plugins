# 连接配置（可选）

默认不需要任何配置文件。直接调用工具时传 `host`/`port`/`user`/`password`，或用 `db_add_connection` 注册到内存即可。

需要固定一批常用连接时才用下面的方式，作为默认值：

## 方式一：settings.json

`~/.claude/settings.json`：

```json
{
  "env": {
    "DB_CONNECTIONS": "{\"mysql-dev\":{\"type\":\"mysql\",\"host\":\"127.0.0.1\",\"port\":3306,\"database\":\"app\",\"user\":\"root\",\"password\":\"***\"},\"xugu-dev\":{\"type\":\"xugu\",\"host\":\"127.0.0.1\",\"port\":5138,\"database\":\"SYSTEM\",\"user\":\"SYSDBA\",\"password\":\"***\"}}"
  }
}
```

`DB_CONNECTIONS` 是 JSON 字符串，内层引号要转义。

## 方式二：独立文件

```json
{
  "mysql-dev": {"type":"mysql","host":"127.0.0.1","port":3306,"database":"app","user":"root","password":"***"},
  "xugu-dev": {"type":"xugu","host":"127.0.0.1","port":5138,"database":"SYSTEM","user":"SYSDBA","password":"***"}
}
```

设置 `DB_CONFIG_FILE=/path/to/db.json`，文件权限 600。

## 字段

| 字段 | 说明 |
|---|---|
| type | `mysql` 或 `xugu` |
| host / port | 地址与端口 |
| database | MySQL 库名；虚谷为数据库名（如 SYSTEM） |
| user / password | 账号 |
| passwordEnv | 可选，从该环境变量读密码，优先于 password |
| url | 可选，直接给完整 JDBC URL，优先于拼接 |
| schema | 可选，默认 schema |

## 驱动

MCP 自动在 `~/.m2/repository` 找：

- 虚谷：`com/xugu/xugu-jdbc/*/xugu-jdbc-*.jar`
- MySQL：`com/mysql/mysql-connector-j/*` 或 `mysql/mysql-connector-java/*`

找不到时用 `DB_JDBC_CLASSPATH=/path/a.jar:/path/b.jar` 指定，Linux 分隔符为冒号。

## JDBC URL 规则

- MySQL：`jdbc:mysql://host:port/db?sslMode=PREFERRED&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai&characterEncoding=utf8`。优先 TLS，服务器不支持时回退明文；需要强制 TLS 时用 `sslMode=REQUIRED`。
- 虚谷：`jdbc:xugu://host:port/DB?char_set=utf8`

## 安全

- 配置文件权限 600，不提交 git
- 不把密码写进 skill、脚本或对话
- 连接串只在本机使用；远程库确认网络与授权
