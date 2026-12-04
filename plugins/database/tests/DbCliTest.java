import java.math.BigDecimal;
import java.util.LinkedHashMap;
import java.util.Map;

import javax.sql.rowset.serial.SerialBlob;
import javax.sql.rowset.serial.SerialClob;

/** DbCli 纯函数自测，不连数据库。 */
public class DbCliTest {
    public static void main(String[] args) throws Exception {
        Map<String, Object> req = new LinkedHashMap<>();
        req.put("host", "db.local");
        req.put("port", 3306);
        req.put("database", "app");

        String mysql = DbCli.buildUrl(req);
        require(mysql.startsWith("jdbc:mysql://db.local:3306/app"), "MySQL URL");
        require(mysql.contains("sslMode=PREFERRED"), "MySQL 默认优先 TLS");

        req.put("type", "xugu");
        req.put("port", 5138);
        String xugu = DbCli.buildUrl(req);
        require(xugu.startsWith("jdbc:xugu://db.local:5138/app"), "虚谷 URL");
        require(xugu.contains("char_set=utf8"), "虚谷字符集");

        Map<String, Object> noDb = new LinkedHashMap<>();
        noDb.put("type", "xugu");
        noDb.put("host", "db.local");
        try {
            DbCli.buildUrl(noDb);
            throw new AssertionError("虚谷缺库名应报错");
        } catch (IllegalArgumentException expected) {
            require(expected.getMessage().contains("database"), "虚谷缺库名提示");
        }

        req.put("url", "jdbc:mysql://custom/db?sslMode=REQUIRED");
        require(DbCli.buildUrl(req).equals("jdbc:mysql://custom/db?sslMode=REQUIRED"), "显式 URL 优先");

        Object parsed = DbCli.Json.parse("{\"a\":[1,true,null,\"x\"]}");
        require(DbCli.Json.stringify(parsed).equals("{\"a\":[1,true,null,\"x\"]}"), "JSON 往返");

        try {
            DbCli.Json.parse("{\"a\" 1}");
            throw new AssertionError("缺冒号的 JSON 被接受");
        } catch (IllegalArgumentException expected) {
        }

        require(DbCli.intVal("12", 0) == 12, "intVal 解析");
        require(DbCli.intVal("x", 7) == 7, "intVal 默认值");
        require(DbCli.normalize(new BigDecimal("1.20")).equals("1.20"), "带小数位保持字符串与 scale");
        require(DbCli.normalize(new BigDecimal("0")).equals(0L), "整数型 BigDecimal 返回数字");
        require(DbCli.normalize(new BigDecimal("123456789012345678901")).equals("123456789012345678901"), "超安全整数范围保持字符串");
        require(DbCli.normalize(new byte[]{1, 2}).equals("AQI="), "byte[] 转 Base64");

        // CLOB/BLOB：修复前虚谷 CLOB 会返回 com.xugu.cloudjdbc.Clob@xxx
        SerialClob clob = new SerialClob("虚谷CLOB测试内容".toCharArray());
        require(DbCli.normalize(clob).equals("虚谷CLOB测试内容"), "CLOB 转字符串");
        String longText = new String(new char[300]).replace('\0', 'x');
        SerialClob bigClob = new SerialClob(longText.toCharArray());
        String cut = (String) DbCli.normalize(bigClob, 100);
        require(cut.startsWith("x") && cut.contains("已截断"), "CLOB 截断标记");
        require(DbCli.normalize(new SerialBlob(new byte[]{1, 2})).equals("AQI="), "BLOB 转 Base64");

        // 只读预检
        require(DbCli.countStatements("SELECT 1") == 1, "单语句计数");
        require(DbCli.countStatements("SELECT 1;") == 1, "结尾分号不算多语句");
        require(DbCli.countStatements("SELECT 1; SELECT 2") == 2, "多语句计数");
        require(DbCli.countStatements("SELECT ';' FROM dual") == 1, "字面量中的分号不算多语句");
        require(DbCli.countStatements("SELECT 1 -- ;\n") == 1, "注释中的分号不算多语句");
        require(DbCli.normalizeSql("  SELECT 1 ;  ").equals("SELECT 1"), "normalizeSql 去结尾分号");

        DbCli.checkReadOnly("SELECT * FROM t");
        DbCli.checkReadOnly("select 1");
        DbCli.checkReadOnly("WITH x AS (SELECT 1) SELECT * FROM x");
        DbCli.checkReadOnly("SELECT * FROM t FOR UPDATE");
        DbCli.checkReadOnly("SHOW CREATE TABLE t");
        DbCli.checkReadOnly("SHOW TABLES");
        DbCli.checkReadOnly("EXPLAIN DELETE FROM t");
        DbCli.checkReadOnly("SELECT 'DELETE FROM t' AS s");
        DbCli.checkReadOnly("SELECT delete_flag FROM t");

        expectDenied("INSERT INTO t VALUES (1)");
        expectDenied("UPDATE t SET a = 1");
        expectDenied("DELETE FROM t");
        expectDenied("DROP TABLE t");
        expectDenied("CREATE TABLE t (a int)");
        expectDenied("TRUNCATE TABLE t");
        expectDenied("WITH x AS (SELECT 1) DELETE FROM t");
        expectDenied("SELECT * INTO OUTFILE '/tmp/x' FROM t");
        expectDenied("BEGIN");

        System.out.println("DbCli self-test OK");
    }

    private static void expectDenied(String sql) {
        try {
            DbCli.checkReadOnly(DbCli.normalizeSql(sql));
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError("db_query 未拦截写语句：" + sql);
    }

    private static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }
}
