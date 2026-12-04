import java.sql.Connection;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * 虚谷（XuguDB）方言。
 *
 * <p>与 MySQL 的差异集中在：JDBC URL 必须带库名、元数据用 schema 定位、对象名默认大写、
 * 驱动 setReadOnly 不生效且对写语句会先执行再抛空指针。
 *
 * @author zhengrenfu
 * @since 2026-12-04
 * @version 0.3.1
 */
public class XuguDialect implements Dialect {
    @Override
    public String name() {
        return "xugu";
    }

    @Override
    public String defaultHost() {
        return "127.0.0.1";
    }

    @Override
    public String defaultPort() {
        return "5138";
    }

    @Override
    public String[] driverClasses() {
        return new String[]{"com.xugu.cloudjdbc.Driver"};
    }

    @Override
    public String buildUrl(Map<String, Object> req) {
        String database = Support.str(req.get("database"), "").trim();
        if (database.isEmpty()) {
            throw new IllegalArgumentException("虚谷 JDBC 必须指定 database（库名），例如 RUNNET_ADMIN；"
                    + "只给 host/port 时驱动会报 E50015。可先用已知库名连上，再用 db_list_schemas 查看其他 schema");
        }
        return "jdbc:xugu://" + Support.str(req.get("host"), defaultHost())
                + ":" + Support.str(req.get("port"), defaultPort())
                + "/" + database + "?char_set=utf8";
    }

    @Override
    public String catalog(Map<String, Object> req) {
        return null;
    }

    @Override
    public String schema(Map<String, Object> req) {
        return Support.str(req.get("schema"), null);
    }

    @Override
    public List<String> tableCandidates(String table) {
        String upper = table.toUpperCase(Locale.ROOT);
        if (upper.equals(table)) return Arrays.asList(table);
        return Arrays.asList(table, upper);
    }

    @Override
    public String missingTableNote(String table) {
        return "未找到表 " + table + " 的列信息；虚谷对象名区分大小写且默认大写，"
                + "可试大写表名或先 db_list_tables 确认";
    }

    @Override
    public List<String> listSchemas(Connection conn) throws SQLException {
        List<String> rows = new ArrayList<>();
        try (ResultSet rs = conn.getMetaData().getSchemas()) {
            while (rs.next()) rows.add(rs.getString("TABLE_SCHEM"));
        }
        return rows;
    }

    @Override
    public Set<String> writeKeywords() {
        // 虚谷具备 MERGE、UPSERT、CALL 等写法；ANALYZE 会改统计信息，同样不算只读。
        return Dialect.union(BASE_WRITE_KEYWORDS, "MERGE", "UPSERT", "ANALYZE");
    }

    @Override
    public String toString() {
        return "xugu";
    }
}
