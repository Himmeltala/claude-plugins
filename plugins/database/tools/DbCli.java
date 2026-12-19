import java.io.*;
import java.math.BigDecimal;
import java.sql.*;
import java.util.*;

/**
 * 数据库命令桥：从标准输入读 JSON 请求，用 JDBC 执行，向标准输出写 JSON。
 *
 * <p>支持 MySQL 与虚谷，密码仅经标准输入传递，不出现在命令行参数。
 * 方言差异（URL、元数据语义、大小写、SQL 预检关键字）由 {@link Dialect} 承载，
 * 本类只负责协议、执行与结果输出。
 *
 */
public class DbCli {
    static final int MAX_ROWS_LIMIT = 5000;

    /**
     * 不返回影响行数的语句类型：MySQL 报 0、虚谷报 -1，统一为 null。
     */
    static final Set<String> DDL_KEYWORDS = new HashSet<>(Arrays.asList(
            "CREATE", "DROP", "ALTER", "TRUNCATE", "RENAME", "COMMENT", "GRANT", "REVOKE",
            "ANALYZE", "OPTIMIZE", "VACUUM", "REINDEX"));
    /**
     * 会话/管理类语句，同样没有"影响行数"的概念。
     */
    static final Set<String> CONTROL_KEYWORDS = new HashSet<>(Arrays.asList(
            "SET", "USE", "LOCK", "UNLOCK", "COMMIT", "ROLLBACK", "SAVEPOINT", "BEGIN", "START",
            "CALL", "EXEC", "EXECUTE", "KILL", "SHUTDOWN", "INSTALL", "UNINSTALL", "FLUSH"));

    public static void main(String[] args) throws Exception {
        String input = new String(System.in.readAllBytes(), "UTF-8");
        Map<String, Object> out = new LinkedHashMap<>();
        try {
            Map<String, Object> req = (Map<String, Object>) Json.parse(input);
            String action = Support.str(req.get("action"), "");
            Dialect dialect = Dialect.of(Support.str(req.get("type"), "mysql"));
            for (String driver : dialect.driverClasses()) {
                try {
                    Class.forName(driver);
                } catch (Throwable ignored) {}
            }
            String url = resolveUrl(req, dialect);
            String user = Support.str(req.get("user"), "");
            String password = Support.str(req.get("password"), "");

            try (Connection conn = DriverManager.getConnection(url, user, password)) {
                conn.setAutoCommit(true);
                out.put("ok", true);
                out.put("type", dialect.name());
                switch (action) {
                    case "ping": {
                        out.put("valid", conn.isValid(5));
                        out.put("product", conn.getMetaData().getDatabaseProductName());
                        out.put("version", conn.getMetaData().getDatabaseProductVersion());
                        break;
                    }
                    case "list_tables":
                        listTables(conn, req, out, dialect);
                        break;
                    case "describe_table":
                        describeTable(conn, req, out, dialect);
                        break;
                    case "list_schemas":
                        out.put("schemas", dialect.listSchemas(conn));
                        break;
                    case "query":
                        runSql(conn, req, out, true, dialect);
                        break;
                    case "execute":
                        runSql(conn, req, out, false, dialect);
                        break;
                    default:
                        throw new IllegalArgumentException("未知 action：" + action);
                }
            }
        } catch (Exception e) {
            out.clear();
            out.put("ok", false);
            out.put("error", describeError(e));
        }
        System.out.write(Json.stringify(out).getBytes("UTF-8"));
        System.out.flush();
    }

    /**
     * 显式 url 优先，否则按方言拼。
     */
    static String resolveUrl(Map<String, Object> req, Dialect dialect) {
        String url = Support.str(req.get("url"), null);
        return url != null ? url : dialect.buildUrl(req);
    }

    static void listTables(Connection conn, Map<String, Object> req, Map<String, Object> out, Dialect dialect) throws SQLException {
        List<Object> rows = new ArrayList<>();
        try (ResultSet rs = conn.getMetaData().getTables(dialect.catalog(req), dialect.schema(req), "%",
                new String[]{"TABLE", "VIEW"})) {
            while (rs.next()) {
                Map<String, Object> m = new LinkedHashMap<>();
                String schema = rs.getString("TABLE_SCHEM");
                m.put("schema", schema != null ? schema : dialect.fallbackTableSchema(req));
                m.put("name", rs.getString("TABLE_NAME"));
                m.put("type", rs.getString("TABLE_TYPE"));
                rows.add(m);
            }
        }
        out.put("tables", rows);
        out.put("count", rows.size());
    }

    static void describeTable(Connection conn, Map<String, Object> req, Map<String, Object> out, Dialect dialect) throws SQLException {
        String table = Support.str(req.get("table"), null);
        if (table == null || table.trim().isEmpty()) {
            throw new IllegalArgumentException("table 不能为空");
        }
        String catalog = dialect.catalog(req);
        String schema = dialect.schema(req);
        List<Object> rows = new ArrayList<>();
        String resolved = table;
        for (String candidate : dialect.tableCandidates(table)) {
            rows = describe(conn, catalog, schema, candidate, dialect);
            if (!rows.isEmpty()) {
                resolved = candidate;
                break;
            }
        }
        out.put("columns", rows);
        out.put("count", rows.size());
        if (rows.isEmpty()) {
            out.put("note", dialect.missingTableNote(table));
        } else if (!resolved.equals(table)) {
            out.put("resolvedTable", resolved);
            out.put("note", "对象名按 " + resolved + " 解析（" + dialect.name() + " 对象名默认大写）");
        }
    }

    static List<Object> describe(Connection conn, String catalog, String schema, String table, Dialect dialect) throws SQLException {
        List<Object> rows = new ArrayList<>();
        try (ResultSet rs = conn.getMetaData().getColumns(catalog, schema, table, "%")) {
            while (rs.next()) {
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("name", rs.getString("COLUMN_NAME"));
                m.put("type", rs.getString("TYPE_NAME"));
                m.put("size", rs.getInt("COLUMN_SIZE"));
                m.put("nullable", rs.getInt("NULLABLE") == DatabaseMetaData.columnNullable);
                m.put("default", dialect.columnDefault(rs.getString("COLUMN_DEF")));
                rows.add(m);
            }
        }
        return rows;
    }

    static void runSql(Connection conn, Map<String, Object> req, Map<String, Object> out, boolean queryOnly, Dialect dialect) throws SQLException {
        String sql = Support.str(req.get("sql"), null);
        if (sql == null || sql.trim().isEmpty()) throw new IllegalArgumentException("sql 不能为空");
        String body = normalizeSql(sql);
        if (body.isEmpty()) throw new IllegalArgumentException("sql 不含可执行内容");
        int statements = countStatements(body);
        if (statements > 1) {
            throw new IllegalArgumentException("一次只执行一条语句；检测到 " + statements + " 条。"
                    + "驱动会部分执行后再报错，结果不可控，请拆成多次调用。"
                    + (queryOnly ? "（db_query 只接受单条只读查询）" : "（多语句原子操作不在本工具范围）"));
        }
        if (queryOnly) checkReadOnly(body, dialect);
        if (queryOnly) {
            boolean driverReadOnly = false;
            try {
                conn.setReadOnly(true);
                driverReadOnly = conn.isReadOnly();
            } catch (SQLException ignored) {}
            // 固定两个字段：SQL 预检始终生效；驱动只读因方言而异（MySQL 支持，虚谷不支持）。
            Map<String, Object> guard = new LinkedHashMap<>();
            guard.put("sqlPrecheck", true);
            guard.put("driverReadOnly", driverReadOnly);
            out.put("writeGuard", guard);
        }
        List<Object> params = (List<Object>) req.get("params");
        try (PreparedStatement ps = conn.prepareStatement(sql)) {
            if (params != null) {
                for (int i = 0; i < params.size(); i++) ps.setObject(i + 1, params.get(i));
            }
            if (queryOnly) {
                try (ResultSet rs = ps.executeQuery()) {
                    writeResultSet(rs, req, out);
                } catch (SQLException e) {
                    throw enrich(e, sql);
                }
                return;
            }
            boolean hasRs;
            try {
                hasRs = ps.execute();
            } catch (SQLException e) {
                throw enrich(e, sql);
            }
            if (hasRs) {
                try (ResultSet rs = ps.getResultSet()) {
                    writeResultSet(rs, req, out);
                }
            } else {
                String statementType = statementType(sql);
                out.put("statement", statementType);
                if ("dml".equals(statementType)) {
                    out.put("updateCount", ps.getUpdateCount());
                } else {
                    out.put("updateCount", null);
                    out.put("note", "该语句没有影响行数（MySQL 报 0、虚谷报 -1，此处统一为 null）；"
                            + "语句已被数据库接受，可用 db_list_tables / db_describe_table 复核");
                }
            }
            List<Object> warnings = new ArrayList<>();
            @SuppressWarnings("resource")
            SQLWarning warning = ps.getWarnings();
            while (warning != null) {
                warnings.add(warning.getMessage());
                warning = warning.getNextWarning();
            }
            if (!warnings.isEmpty()) out.put("warnings", warnings);
        }
    }

    /**
     * 去掉注释与结尾分号，保留语句本体。
     */
    static String normalizeSql(String sql) {
        String stripped = maskLiterals(sql).trim();
        while (stripped.endsWith(";")) stripped = stripped.substring(0, stripped.length() - 1).trim();
        return stripped;
    }

    /**
     * 把字符串字面量与注释替换为空格，避免误判其中的关键字。
     */
    static String maskLiterals(String sql) {
        StringBuilder b = new StringBuilder();
        int i = 0;
        int n = sql.length();
        while (i < n) {
            char c = sql.charAt(i);
            if (c == '\'' || c == '"' || c == '`') {
                i = skipQuoted(sql, i, c);
                b.append(' ');
                continue;
            }
            if (c == '-' && i + 1 < n && sql.charAt(i + 1) == '-') {
                while (i < n && sql.charAt(i) != '\n') i++;
                b.append(' ');
                continue;
            }
            if (c == '/' && i + 1 < n && sql.charAt(i + 1) == '*') {
                i += 2;
                while (i + 1 < n && !(sql.charAt(i) == '*' && sql.charAt(i + 1) == '/')) i++;
                i = Math.min(n, i + 2);
                b.append(' ');
                continue;
            }
            b.append(c);
            i++;
        }
        return b.toString();
    }

    static int skipQuoted(String s, int start, char quote) {
        int i = start + 1;
        while (i < s.length()) {
            char c = s.charAt(i);
            if (c == quote) {
                if (i + 1 < s.length() && s.charAt(i + 1) == quote) {
                    i += 2;
                    continue;
                }
                return i + 1;
            }
            i++;
        }
        return s.length();
    }

    static int countStatements(String body) {
        String stripped = maskLiterals(body);
        int count = 0;
        for (String part : stripped.split(";")) {
            if (!part.trim().isEmpty()) count++;
        }
        return count;
    }

    /**
     * 拆分标识符与关键字，忽略空白和标点。
     */
    static List<String> tokens(String body) {
        List<String> out = new ArrayList<>();
        StringBuilder cur = new StringBuilder();
        for (char c : maskLiterals(body).toCharArray()) {
            if (Character.isLetterOrDigit(c) || c == '_' || c == '$' || c == '#') {
                cur.append(Character.toUpperCase(c));
            } else if (cur.length() > 0) {
                out.add(cur.toString());
                cur.setLength(0);
            }
        }
        if (cur.length() > 0) out.add(cur.toString());
        return out;
    }

    /**
     * db_query 的只读预检：驱动 setReadOnly 可能不生效，必须在语句层面拦。
     */
    static void checkReadOnly(String body, Dialect dialect) {
        List<String> toks = tokens(body);
        if (toks.isEmpty()) return;
        String first = toks.get(0);
        if (dialect.metaKeywords().contains(first)) return;
        if (!dialect.queryFirstKeywords().contains(first)) {
            throw new IllegalArgumentException("db_query 只执行查询语句（" + String.join("/", sorted(dialect.queryFirstKeywords()))
                    + " 等），当前语句以 " + first + " 开头；写操作请用 db_execute");
        }
        for (int i = 0; i < toks.size(); i++) {
            String t = toks.get(i);
            if (!dialect.writeKeywords().contains(t)) continue;
            if ("UPDATE".equals(t) && i > 0 && "FOR".equals(toks.get(i - 1))) continue;
            throw new IllegalArgumentException("db_query 拒绝写操作：检测到关键字 " + t + "。"
                    + "虚谷等驱动会先执行语句再报错，可能已改动数据；请改用 db_execute，并先确认影响范围");
        }
    }

    /**
     * 按首关键字分 ddl / control / dml：前两类在各驱动下可能是 0 或 -1，没有统一含义。
     */
    static String statementType(String sql) {
        List<String> toks = tokens(sql);
        if (toks.isEmpty()) return "dml";
        String first = toks.get(0);
        if (DDL_KEYWORDS.contains(first)) return "ddl";
        if (CONTROL_KEYWORDS.contains(first)) return "control";
        return "dml";
    }

    static List<String> sorted(Set<String> set) {
        List<String> list = new ArrayList<>(set);
        Collections.sort(list);
        return list;
    }

    /**
     * 驱动抛出的无消息异常（如虚谷只读拦截的 NPE）补上可读说明。
     */
    static SQLException enrich(SQLException e, String sql) {
        String msg = e.getMessage();
        if (msg != null && !msg.trim().isEmpty()) return e;
        List<String> toks = tokens(sql);
        String first = toks.isEmpty() ? "" : toks.get(0);
        return new SQLException("驱动返回空错误信息（" + e.getClass().getSimpleName() + "），语句首关键字 "
                + first + "；常见原因是驱动拒绝该语句或只读拦截异常，请用 db_execute 重试或检查 SQL", e.getSQLState(), e.getErrorCode());
    }

    static String describeError(Exception e) {
        String msg = e.getMessage();
        if (msg == null || msg.trim().isEmpty()) {
            return e.getClass().getSimpleName() + "：驱动未返回错误信息；请检查 SQL 与连接权限";
        }
        return e.getClass().getSimpleName() + ": " + msg;
    }

    static void writeResultSet(ResultSet rs, Map<String, Object> req, Map<String, Object> out) throws SQLException {
        ResultSetMetaData md = rs.getMetaData();
        int n = md.getColumnCount();
        List<String> cols = new ArrayList<>();
        for (int i = 1; i <= n; i++) cols.add(md.getColumnLabel(i));
        int maxRows = Support.intVal(req.get("maxRows"), 200);
        if (maxRows < 0) maxRows = 200;
        if (maxRows > MAX_ROWS_LIMIT) {
            throw new IllegalArgumentException("maxRows 上限为 " + MAX_ROWS_LIMIT + "，请分页");
        }
        int lobLimit = Support.intVal(req.get("maxLobChars"), Support.MAX_LOB_CHARS);
        if (lobLimit <= 0) lobLimit = Support.MAX_LOB_CHARS;
        if (lobLimit > Support.MAX_LOB_LIMIT) {
            throw new IllegalArgumentException("maxLobChars 上限为 " + Support.MAX_LOB_LIMIT);
        }
        List<Object> rows = new ArrayList<>();
        boolean truncated = false;
        while (rs.next()) {
            if (rows.size() >= maxRows) {
                truncated = true;
                break;
            }
            List<Object> row = new ArrayList<>();
            for (int i = 1; i <= n; i++) row.add(Support.normalize(rs.getObject(i), lobLimit));
            rows.add(row);
        }
        out.put("columns", cols);
        out.put("rows", rows);
        out.put("rowCount", rows.size());
        out.put("maxRows", maxRows);
        out.put("truncated", truncated);
    }

    /**
     * 极简 JSON 解析/序列化，避免额外依赖。
     */
    static class Json {
        static Object parse(String s) {
            P p = new P(s);
            Object value = p.value();
            p.ws();
            if (p.i != s.length()) throw new IllegalArgumentException("JSON 尾部有多余内容");
            return value;
        }
        static String stringify(Object o) {
            if (o == null) return "null";
            if (o instanceof String) return quote((String) o);
            if (o instanceof Number || o instanceof Boolean) return String.valueOf(o);
            if (o instanceof Map) {
                StringBuilder b = new StringBuilder("{");
                boolean first = true;
                for (Object e : ((Map<?, ?>) o).entrySet()) {
                    Map.Entry<?, ?> en = (Map.Entry<?, ?>) e;
                    if (!first) b.append(',');
                    first = false;
                    b.append(quote(String.valueOf(en.getKey()))).append(':').append(stringify(en.getValue()));
                }
                return b.append('}').toString();
            }
            if (o instanceof List) {
                StringBuilder b = new StringBuilder("[");
                boolean first = true;
                for (Object v : (List<?>) o) { if (!first) b.append(','); first = false; b.append(stringify(v)); }
                return b.append(']').toString();
            }
            return quote(String.valueOf(o));
        }
        static String quote(String s) {
            StringBuilder b = new StringBuilder("\"");
            for (char c : s.toCharArray()) {
                switch (c) {
                    case '"': b.append("\\\""); break;
                    case '\\': b.append("\\\\"); break;
                    case '\n': b.append("\\n"); break;
                    case '\r': b.append("\\r"); break;
                    case '\t': b.append("\\t"); break;
                    default:
                        if (c < 0x20) b.append(String.format("\\u%04x", (int) c)); else b.append(c);
                }
            }
            return b.append('"').toString();
        }
        static class P {
            final String s; int i = 0;
            P(String s) { this.s = s; }
            Object value() {
                ws();
                if (i >= s.length()) return null;
                char c = s.charAt(i);
                if (c == '{') return obj();
                if (c == '[') return arr();
                if (c == '"') return str();
                if (s.startsWith("true", i)) { i += 4; return true; }
                if (s.startsWith("false", i)) { i += 5; return false; }
                if (s.startsWith("null", i)) { i += 4; return null; }
                return num();
            }
            Map<String, Object> obj() {
                Map<String, Object> m = new LinkedHashMap<>();
                i++; ws();
                if (i < s.length() && s.charAt(i) == '}') { i++; return m; }
                if (i >= s.length()) throw new IllegalArgumentException("JSON 对象未闭合");
                while (i < s.length()) {
                    ws();
                    if (i >= s.length() || s.charAt(i) != '"') throw new IllegalArgumentException("JSON 对象的键必须是字符串");
                    String k = str(); ws();
                    if (i >= s.length() || s.charAt(i) != ':') throw new IllegalArgumentException("JSON 对象缺少冒号");
                    i++; ws(); m.put(k, value()); ws();
                    if (i >= s.length()) throw new IllegalArgumentException("JSON 对象未闭合");
                    char c = s.charAt(i++);
                    if (c == '}') break;
                    if (c != ',') throw new IllegalArgumentException("JSON 对象分隔符错误");
                }
                return m;
            }
            List<Object> arr() {
                List<Object> a = new ArrayList<>();
                i++; ws();
                if (i < s.length() && s.charAt(i) == ']') { i++; return a; }
                if (i >= s.length()) throw new IllegalArgumentException("JSON 数组未闭合");
                while (i < s.length()) {
                    a.add(value()); ws();
                    if (i >= s.length()) throw new IllegalArgumentException("JSON 数组未闭合");
                    char c = s.charAt(i++);
                    if (c == ']') break;
                    if (c != ',') throw new IllegalArgumentException("JSON 数组分隔符错误");
                }
                return a;
            }
            String str() {
                StringBuilder b = new StringBuilder(); i++;
                boolean closed = false;
                while (i < s.length()) {
                    char c = s.charAt(i++);
                    if (c == '"') { closed = true; break; }
                    if (c == '\\') {
                        if (i >= s.length()) throw new IllegalArgumentException("JSON 转义不完整");
                        char e = s.charAt(i++);
                        switch (e) {
                            case 'n': b.append('\n'); break;
                            case 'r': b.append('\r'); break;
                            case 't': b.append('\t'); break;
                            case 'u':
                                if (i + 4 > s.length()) throw new IllegalArgumentException("JSON unicode 转义不完整");
                                b.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                                i += 4;
                                break;
                            default: b.append(e);
                        }
                    } else b.append(c);
                }
                if (!closed) throw new IllegalArgumentException("JSON 字符串未闭合");
                return b.toString();
            }
            Object num() {
                int st = i;
                while (i < s.length() && "-+0123456789.eE".indexOf(s.charAt(i)) >= 0) i++;
                String n = s.substring(st, i);
                if (n.isEmpty()) throw new IllegalArgumentException("JSON 数字为空");
                if (n.startsWith("+")) throw new IllegalArgumentException("JSON 数字不能以 + 开头");
                if (n.contains(".") || n.contains("e") || n.contains("E")) return Double.parseDouble(n);
                return Long.parseLong(n);
            }
            void ws() { while (i < s.length() && Character.isWhitespace(s.charAt(i))) i++; }
        }
    }
}
