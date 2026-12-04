import java.sql.Connection;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * MySQL / MariaDB 方言。
 *
 * @author zhengrenfu
 * @since 2026-12-04
 * @version 0.3.1
 */
public class MysqlDialect implements Dialect {
    @Override
    public String name() {
        return "mysql";
    }

    @Override
    public String defaultHost() {
        return "127.0.0.1";
    }

    @Override
    public String defaultPort() {
        return "3306";
    }

    @Override
    public String[] driverClasses() {
        return new String[]{"com.mysql.cj.jdbc.Driver", "org.mariadb.jdbc.Driver"};
    }

    @Override
    public String buildUrl(Map<String, Object> req) {
        return "jdbc:mysql://" + Support.str(req.get("host"), defaultHost())
                + ":" + Support.str(req.get("port"), defaultPort())
                + "/" + Support.str(req.get("database"), "")
                + "?sslMode=PREFERRED&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai&characterEncoding=utf8";
    }

    @Override
    public String catalog(Map<String, Object> req) {
        return Support.str(req.get("database"), null);
    }

    @Override
    public String schema(Map<String, Object> req) {
        // MySQL 的 schema 与 catalog 同义；显式传 schema 时仍透传，保持既有行为。
        return Support.str(req.get("schema"), null);
    }

    @Override
    public List<String> tableCandidates(String table) {
        return Collections.singletonList(table);
    }

    @Override
    public String missingTableNote(String table) {
        return "未找到表 " + table + " 的列信息；确认当前库名与表名，可用 db_list_tables 列出";
    }

    @Override
    public List<String> listSchemas(Connection conn) throws SQLException {
        List<String> rows = new ArrayList<>();
        try (ResultSet rs = conn.getMetaData().getCatalogs()) {
            while (rs.next()) rows.add(rs.getString("TABLE_CAT"));
        }
        return rows;
    }

    @Override
    public String columnDefault(String raw) {
        return Support.nullDefault(raw);
    }

    @Override
    public String fallbackTableSchema(Map<String, Object> req) {
        return catalog(req);
    }

    @Override
    public Set<String> writeKeywords() {
        // MySQL 特有的写入/状态变更语句：REPLACE INTO、OPTIMIZE TABLE、LOAD DATA、KILL 等。
        return Dialect.union(BASE_WRITE_KEYWORDS,
                "REPLACE", "OPTIMIZE", "ANALYZE", "FLUSH", "KILL", "RESET",
                "PURGE", "INSTALL", "UNINSTALL", "LOAD", "SHUTDOWN");
    }

    @Override
    public String toString() {
        return "mysql";
    }
}
