import java.sql.Connection;
import java.sql.SQLException;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * 数据库方言：只承载驱动、URL、元数据语义与 SQL 预检策略的差异。
 *
 * <p>执行本身交给 JDBC（DriverManager / PreparedStatement / ResultSet / DatabaseMetaData），
 * 因此这里没有 SQL 拼装，也没有 DAO 层。
 *
 */
public interface Dialect {
    /**
     * 写操作关键字基础集合，方言按需追加。
     */
    Set<String> BASE_WRITE_KEYWORDS = Collections.unmodifiableSet(new LinkedHashSet<>(Arrays.asList(
            "INSERT", "UPDATE", "DELETE", "TRUNCATE", "DROP", "ALTER", "CREATE", "RENAME",
            "GRANT", "REVOKE", "COMMIT", "ROLLBACK", "SAVEPOINT", "SET", "INTO",
            "LOCK", "UNLOCK", "CALL", "EXEC", "EXECUTE")));

    /**
     * db_query 允许的首关键字（需再扫描写操作）。
     */
    Set<String> BASE_QUERY_KEYWORDS = Collections.unmodifiableSet(new LinkedHashSet<>(Arrays.asList(
            "SELECT", "WITH", "VALUES", "TABLE")));

    /**
     * 元数据类首关键字：直接放行。
     */
    Set<String> BASE_META_KEYWORDS = Collections.unmodifiableSet(new LinkedHashSet<>(Arrays.asList(
            "SHOW", "EXPLAIN", "DESC", "DESCRIBE")));

    static Dialect of(String type) {
        String key = type == null ? "mysql" : type.trim().toLowerCase(Locale.ROOT);
        switch (key) {
            case "":
            case "mysql":
            case "mariadb":
                return new MysqlDialect();
            case "xugu":
                return new XuguDialect();
            default:
                throw new IllegalArgumentException("不支持的数据库类型：" + type + "；支持 mysql（含 mariadb）、xugu");
        }
    }

    static Set<String> union(Set<String> base, String... extra) {
        Set<String> merged = new LinkedHashSet<>(base);
        merged.addAll(Arrays.asList(extra));
        return Collections.unmodifiableSet(merged);
    }

    String name();

    String defaultHost();

    String defaultPort();

    /**
     * 需要预加载的 JDBC 驱动类，加载失败可忽略。
     */
    String[] driverClasses();

    /**
     * host/port/database 拼 JDBC URL；显式 url 优先。
     */
    String buildUrl(Map<String, Object> req);

    /**
     * MySQL 用 catalog（库名）定位表；虚谷用 schema。
     */
    String catalog(Map<String, Object> req);

    String schema(Map<String, Object> req);

    /**
     * 表名查找候选，按顺序尝试，用于大小写不敏感的方言。
     */
    List<String> tableCandidates(String table);

    /**
     * 查不到列时的提示。
     */
    String missingTableNote(String table);

    List<String> listSchemas(Connection conn) throws SQLException;

    /**
     * 列默认值原样返回即可；MySQL 需要把裸 "NULL" 归成空。
     */
    default String columnDefault(String raw) {
        return raw;
    }

    /**
     * list_tables 里 TABLE_SCHEM 为空时的补位值。
     */
    default String fallbackTableSchema(Map<String, Object> req) {
        return null;
    }

    default Set<String> queryFirstKeywords() {
        return BASE_QUERY_KEYWORDS;
    }

    default Set<String> metaKeywords() {
        return BASE_META_KEYWORDS;
    }

    default Set<String> writeKeywords() {
        return BASE_WRITE_KEYWORDS;
    }
}
