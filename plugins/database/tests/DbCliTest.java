import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.LinkedHashMap;
import java.util.Map;

import javax.sql.rowset.serial.SerialBlob;
import javax.sql.rowset.serial.SerialClob;

/**
 * DbCli / Dialect 纯函数自测，不连数据库。
 */
public class DbCliTest {
    public static void main(String[] args) throws Exception {
        Map<String, Object> req = new LinkedHashMap<>();
        req.put("host", "db.local");
        req.put("port", 3306);
        req.put("database", "app");

        Dialect mysql = Dialect.of("mysql");
        Dialect xugu = Dialect.of("xugu");

        // 方言注册
        require(Dialect.of(null).name().equals("mysql"), "缺省类型为 mysql");
        require(Dialect.of("MariaDB").name().equals("mysql"), "mariadb 归入 mysql");
        require(Dialect.of("XUGU").name().equals("xugu"), "类型大小写不敏感");
        try {
            Dialect.of("oracle");
            throw new AssertionError("未知类型应报错");
        } catch (IllegalArgumentException expected) {
            require(expected.getMessage().contains("不支持的数据库类型"), "未知类型提示");
        }

        // URL
        require(mysql.buildUrl(req).startsWith("jdbc:mysql://db.local:3306/app"), "MySQL URL");
        require(mysql.buildUrl(req).contains("sslMode=PREFERRED"), "MySQL 默认优先 TLS");
        require(mysql.defaultPort().equals("3306") && xugu.defaultPort().equals("5138"), "默认端口");
        Map<String, Object> xuguReq = new LinkedHashMap<>();
        xuguReq.put("host", "db.local");
        xuguReq.put("database", "app");
        require(xugu.buildUrl(xuguReq).startsWith("jdbc:xugu://db.local:5138/app"), "虚谷 URL 与默认端口");
        require(xugu.buildUrl(xuguReq).contains("char_set=utf8"), "虚谷字符集");
        xuguReq.put("port", 5139);
        require(xugu.buildUrl(xuguReq).contains(":5139/"), "虚谷显式端口");

        Map<String, Object> noDb = new LinkedHashMap<>();
        noDb.put("host", "db.local");
        try {
            xugu.buildUrl(noDb);
            throw new AssertionError("虚谷缺库名应报错");
        } catch (IllegalArgumentException expected) {
            require(expected.getMessage().contains("database"), "虚谷缺库名提示");
        }
        require(mysql.buildUrl(noDb).startsWith("jdbc:mysql://db.local:3306/"), "MySQL 允许空库名");

        // 显式 url 优先
        req.put("url", "jdbc:mysql://custom/db?sslMode=REQUIRED");
        require(DbCli.resolveUrl(req, mysql).equals("jdbc:mysql://custom/db?sslMode=REQUIRED"), "显式 URL 优先");
        require(DbCli.resolveUrl(req, xugu).equals("jdbc:mysql://custom/db?sslMode=REQUIRED"), "显式 URL 与方言无关");
        req.remove("url");

        // 元数据定位
        Map<String, Object> meta = new LinkedHashMap<>();
        meta.put("database", "app");
        meta.put("schema", "s1");
        require(mysql.catalog(meta).equals("app"), "MySQL 用 catalog");
        require(mysql.schema(meta).equals("s1"), "MySQL 显式 schema 透传");
        Map<String, Object> onlyDb = new LinkedHashMap<>();
        onlyDb.put("database", "app");
        require(mysql.schema(onlyDb) == null, "MySQL 无 schema 时为 null");
        require(xugu.catalog(meta) == null, "虚谷不用 catalog");
        require(xugu.schema(meta).equals("s1"), "虚谷用 schema");

        // 表名候选
        require(mysql.tableCandidates("plg_t").equals(java.util.Collections.singletonList("plg_t")), "MySQL 表名候选");
        require(xugu.tableCandidates("plg_t").equals(java.util.Arrays.asList("plg_t", "PLG_T")), "虚谷大写回退");
        require(xugu.tableCandidates("PLG_T").equals(java.util.Collections.singletonList("PLG_T")), "已大写不重复");

        // 关键字策略
        require(mysql.writeKeywords().contains("REPLACE"), "MySQL REPLACE 视为写操作");
        require(mysql.writeKeywords().contains("LOAD"), "MySQL LOAD 视为写操作");
        require(xugu.writeKeywords().contains("MERGE"), "虚谷 MERGE 视为写操作");
        require(!mysql.writeKeywords().contains("MERGE"), "MySQL 不额外拦截 MERGE");
        require(mysql.queryFirstKeywords().contains("SELECT"), "查询首关键字");
        require(xugu.metaKeywords().contains("SHOW"), "元数据关键字");

        // JSON
        Object parsed = DbCli.Json.parse("{\"a\":[1,true,null,\"x\"]}");
        require(DbCli.Json.stringify(parsed).equals("{\"a\":[1,true,null,\"x\"]}"), "JSON 往返");
        try {
            DbCli.Json.parse("{\"a\" 1}");
            throw new AssertionError("缺冒号的 JSON 被接受");
        } catch (IllegalArgumentException expected) {
        }

        // 结果归一化
        require(Support.intVal("12", 0) == 12, "intVal 解析");
        require(Support.intVal("x", 7) == 7, "intVal 默认值");
        require(Support.normalize(new BigDecimal("1.20")).equals("1.20"), "带小数位保持字符串与 scale");
        require(Support.normalize(new BigDecimal("0")).equals(0L), "整数型 BigDecimal 返回数字");
        require(Support.normalize(new BigDecimal("123456789012345678901")).equals("123456789012345678901"), "超安全整数范围保持字符串");
        require(Support.normalize(new byte[]{1, 2}).equals("AQI="), "byte[] 转 Base64");
        SerialClob clob = new SerialClob("虚谷CLOB测试内容".toCharArray());
        require(Support.normalize(clob).equals("虚谷CLOB测试内容"), "CLOB 转字符串");
        String longText = new String(new char[300]).replace('\0', 'x');
        String cut = (String) Support.normalize(new SerialClob(longText.toCharArray()), 100);
        require(cut.startsWith("x") && cut.contains("已截断"), "CLOB 截断标记");
        require(Support.normalize(new SerialBlob(new byte[]{1, 2})).equals("AQI="), "BLOB 转 Base64");

        // 时间格式统一：MySQL 给 2026-12-04T08:30，虚谷给 2026-12-04 08:30:00.0，统一成后者
        require(Support.normalize(java.sql.Timestamp.valueOf("2026-12-04 08:30:00")).equals("2026-12-04 08:30:00"), "Timestamp 整秒");
        require(Support.normalize(java.sql.Timestamp.valueOf("2026-12-04 08:30:00.123")).equals("2026-12-04 08:30:00.123"), "Timestamp 毫秒");
        require(Support.normalize(java.sql.Timestamp.valueOf("2026-12-04 08:30:00.123456")).equals("2026-12-04 08:30:00.123456"), "Timestamp 微秒");
        require(Support.normalize(java.sql.Date.valueOf("2026-12-04")).equals("2026-12-04"), "Date 只有日期");
        require(Support.normalize(LocalDateTime.of(2026, 12, 4, 8, 30)).equals("2026-12-04 08:30:00"), "LocalDateTime");
        require(Support.normalize(LocalTime.of(8, 30, 0, 500000000)).equals("08:30:00.500"), "LocalTime 毫秒");
        require(Support.normalize(OffsetDateTime.of(2026, 12, 4, 8, 30, 0, 0, ZoneOffset.ofHours(8)))
                .equals("2026-12-04 08:30:00+08:00"), "OffsetDateTime 带偏移");
        require(Support.normalize(java.sql.Timestamp.valueOf("2026-12-04 08:30:00.999")).equals("2026-12-04 08:30:00.999"), "毫秒补零");

        // 默认值归一化：MySQL 裸 NULL 表示无默认值，字面量 'NULL' 带引号
        require(Support.nullDefault("NULL") == null, "裸 NULL 归空");
        require(Support.nullDefault("null") == null, "大小写不敏感");
        require(Support.nullDefault("'NULL'").equals("'NULL'"), "字面量默认保留");
        require(Support.nullDefault("0").equals("0"), "数字默认保留");
        require(Support.nullDefault(null) == null, "null 保持 null");
        require(mysql.columnDefault("NULL") == null, "MySQL 方言归空");
        require(xugu.columnDefault("NULL").equals("NULL"), "虚谷方言原样");

        // list_tables 的 schema 补位
        require(mysql.fallbackTableSchema(meta).equals("app"), "MySQL schema 补库名");
        require(xugu.fallbackTableSchema(meta) == null, "虚谷不补位");

        // 语句解析
        require(DbCli.countStatements("SELECT 1") == 1, "单语句计数");
        require(DbCli.countStatements("SELECT 1;") == 1, "结尾分号不算多语句");
        require(DbCli.countStatements("SELECT 1; SELECT 2") == 2, "多语句计数");
        require(DbCli.countStatements("SELECT ';' FROM dual") == 1, "字面量中的分号不算多语句");
        require(DbCli.countStatements("SELECT 1 -- ;\n") == 1, "注释中的分号不算多语句");
        require(DbCli.normalizeSql("  SELECT 1 ;  ").equals("SELECT 1"), "normalizeSql 去结尾分号");

        // 语句类型：DDL/control 的影响行数在各驱动下不一致，统一为 null
        require(DbCli.statementType("CREATE TABLE t (a int)").equals("ddl"), "CREATE 归 DDL");
        require(DbCli.statementType("drop table t").equals("ddl"), "DROP 归 DDL");
        require(DbCli.statementType("TRUNCATE TABLE t").equals("ddl"), "TRUNCATE 归 DDL");
        require(DbCli.statementType("SET autocommit = 0").equals("control"), "SET 归 control");
        require(DbCli.statementType("COMMIT").equals("control"), "COMMIT 归 control");
        require(DbCli.statementType("CALL p()").equals("control"), "CALL 归 control");
        require(DbCli.statementType("INSERT INTO t VALUES (1)").equals("dml"), "INSERT 归 DML");
        require(DbCli.statementType("UPDATE t SET a = 1").equals("dml"), "UPDATE 归 DML");
        require(DbCli.statementType("DELETE FROM t").equals("dml"), "DELETE 归 DML");
        require(DbCli.statementType("REPLACE INTO t VALUES (1)").equals("dml"), "REPLACE 归 DML");
        require(DbCli.statementType("MERGE INTO t USING s ON (t.id = s.id) WHEN MATCHED THEN UPDATE SET t.a = s.a").equals("dml"), "MERGE 归 DML");
        require(DbCli.statementType("SELECT 'DROP TABLE t'").equals("dml"), "字面量里的关键字不算 DDL");

        // 只读预检：放行
        for (String sql : new String[]{
                "SELECT * FROM t", "select 1", "WITH x AS (SELECT 1) SELECT * FROM x",
                "SELECT * FROM t FOR UPDATE", "SHOW CREATE TABLE t", "SHOW TABLES",
                "EXPLAIN DELETE FROM t", "SELECT 'DELETE FROM t' AS s", "SELECT delete_flag FROM t"}) {
            DbCli.checkReadOnly(DbCli.normalizeSql(sql), mysql);
            DbCli.checkReadOnly(DbCli.normalizeSql(sql), xugu);
        }
        DbCli.checkReadOnly("WITH x AS (SELECT 1) SELECT * FROM x", xugu);

        // 只读预检：拦截（两方言各一份）
        for (Dialect dialect : new Dialect[]{mysql, xugu}) {
            for (String sql : new String[]{
                    "INSERT INTO t VALUES (1)", "UPDATE t SET a = 1", "DELETE FROM t",
                    "DROP TABLE t", "CREATE TABLE t (a int)", "TRUNCATE TABLE t",
                    "WITH x AS (SELECT 1) DELETE FROM t", "SELECT * INTO OUTFILE '/tmp/x' FROM t",
                    "BEGIN"}) {
                expectDenied(sql, dialect);
            }
        }
        // 方言专属：MySQL 的 REPLACE INTO，虚谷的 MERGE INTO
        expectDenied("REPLACE INTO t VALUES (1)", mysql);
        expectDenied("MERGE INTO t USING s ON (t.id = s.id) WHEN MATCHED THEN UPDATE SET t.a = s.a", xugu);

        System.out.println("DbCli self-test OK");
    }

    private static void expectDenied(String sql, Dialect dialect) {
        try {
            DbCli.checkReadOnly(DbCli.normalizeSql(sql), dialect);
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError("db_query 未拦截写语句（" + dialect.name() + "）：" + sql);
    }

    private static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }
}
