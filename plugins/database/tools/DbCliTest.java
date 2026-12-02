import java.math.BigDecimal;
import java.util.LinkedHashMap;
import java.util.Map;

/** DbCli 纯函数自测，不连数据库。 */
public class DbCliTest {
    public static void main(String[] args) {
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
        require(DbCli.normalize(new BigDecimal("1.20")).equals("1.20"), "BigDecimal 转字符串");
        require(DbCli.normalize(new byte[]{1, 2}).equals("AQI="), "byte[] 转 Base64");

        System.out.println("DbCli self-test OK");
    }

    private static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }
}
