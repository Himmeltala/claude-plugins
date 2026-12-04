import java.io.*;
import java.math.BigDecimal;
import java.sql.*;
import java.util.*;

/**
 * 数据库命令桥：从标准输入读 JSON 请求，用 JDBC 执行，向标准输出写 JSON。
 *
 * <p>支持 MySQL 与虚谷，密码仅经标准输入传递，不出现在命令行参数。
 *
 * @author zhengrenfu
 * @since 2026-11-27
 * @version 0.3.0
 */
public class DbCli {
    static final int MAX_ROWS_LIMIT = 5000;
    /** 单次返回的 LOB 字符/字节上限，超出截断并标记。 */
    static final int MAX_LOB_CHARS = 100000;
    /** maxLobChars 的硬上限，避免一次把超大对象整个读进内存。 */
    static final int MAX_LOB_LIMIT = 1000000;

    /** db_query 允许的首关键字：元数据类语句直接放行，不做写操作扫描。 */
    static final Set<String> META_KEYWORDS = new HashSet<>(Arrays.asList("SHOW", "EXPLAIN", "DESC", "DESCRIBE"));
    /** db_query 允许的首关键字：需再做写操作扫描。 */
    static final Set<String> READ_KEYWORDS = new HashSet<>(Arrays.asList("SELECT", "WITH", "VALUES", "TABLE"));
    /** 出现在查询里就说明不是只读语句的关键字。 */
    static final Set<String> WRITE_KEYWORDS = new HashSet<>(Arrays.asList(
            "INSERT", "UPDATE", "DELETE", "MERGE", "UPSERT", "REPLACE", "TRUNCATE",
            "DROP", "ALTER", "CREATE", "RENAME", "GRANT", "REVOKE",
            "COMMIT", "ROLLBACK", "SAVEPOINT", "LOCK", "UNLOCK",
            "CALL", "EXEC", "EXECUTE", "SET", "INTO", "ANALYZE", "OPTIMIZE", "VACUUM"));

    static String buildUrl(Map<String, Object> req) {
        String url = str(req.get("url"), null);
        if (url != null) return url;
        String type = str(req.get("type"), "mysql");
        String database = str(req.get("database"), "");
        if ("xugu".equalsIgnoreCase(type)) {
            if (database.trim().isEmpty()) {
                throw new IllegalArgumentException("虚谷 JDBC 必须指定 database（库名），例如 RUNNET_ADMIN；"
                        + "只给 host/port 时驱动会报 E50015。可先用已知库名连上，再用 db_list_schemas 查看其他 schema");
            }
            return "jdbc:xugu://" + str(req.get("host"), "127.0.0.1") + ":" + str(req.get("port"), "5138")
                    + "/" + database + "?char_set=utf8";
        }
        return "jdbc:mysql://" + str(req.get("host"), "127.0.0.1") + ":" + str(req.get("port"), "3306")
                + "/" + database
                + "?sslMode=PREFERRED&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai&characterEncoding=utf8";
    }

    public static void main(String[] args) throws Exception {
        String input = new String(System.in.readAllBytes(), "UTF-8");
        Map<String, Object> out = new LinkedHashMap<>();
        try {
            Map<String, Object> req = (Map<String, Object>) Json.parse(input);
            try {
                Class.forName("com.mysql.cj.jdbc.Driver");
            } catch (Throwable ignored) {}
            try {
                Class.forName("com.xugu.cloudjdbc.Driver");
            } catch (Throwable ignored) {}

            String type = str(req.get("type"), "mysql");
            String url = buildUrl(req);
            String user = str(req.get("user"), "");
            String password = str(req.get("password"), "");
            String action = str(req.get("action"), "");

            try (Connection conn = DriverManager.getConnection(url, user, password)) {
                conn.setAutoCommit(true);
                out.put("ok", true);
                out.put("type", type);
                switch (action) {
                    case "ping": {
                        out.put("valid", conn.isValid(5));
                        out.put("product", conn.getMetaData().getDatabaseProductName());
                        out.put("version", conn.getMetaData().getDatabaseProductVersion());
                        break;
                    }
                    case "list_tables": {
                        List<Object> rows = new ArrayList<>();
                        String schema = str(req.get("schema"), null);
                        String catalog = "mysql".equalsIgnoreCase(type) ? str(req.get("database"), null) : null;
                        try (ResultSet rs = conn.getMetaData().getTables(catalog, schema, "%", new String[]{"TABLE", "VIEW"})) {
                            while (rs.next()) {
                                Map<String, Object> m = new LinkedHashMap<>();
                                m.put("schema", rs.getString("TABLE_SCHEM"));
                                m.put("name", rs.getString("TABLE_NAME"));
                                m.put("type", rs.getString("TABLE_TYPE"));
                                rows.add(m);
                            }
                        }
                        out.put("tables", rows);
                        out.put("count", rows.size());
                        break;
                    }
                    case "describe_table": {
                        String table = str(req.get("table"), null);
                        if (table == null || table.trim().isEmpty()) {
                            throw new IllegalArgumentException("table 不能为空");
                        }
                        String schema = str(req.get("schema"), null);
                        String catalog = "mysql".equalsIgnoreCase(type) ? str(req.get("database"), null) : null;
                        List<Object> rows = describe(conn, catalog, schema, table);
                        String resolved = table;
                        if (rows.isEmpty() && "xugu".equalsIgnoreCase(type) && !table.equals(table.toUpperCase(Locale.ROOT))) {
                            // 虚谷对象名默认大写：小写表名直接查元数据会静默返回空。
                            List<Object> upper = describe(conn, catalog, schema, table.toUpperCase(Locale.ROOT));
                            if (!upper.isEmpty()) {
                                rows = upper;
                                resolved = table.toUpperCase(Locale.ROOT);
                            }
                        }
                        out.put("columns", rows);
                        out.put("count", rows.size());
                        if (!resolved.equals(table)) {
                            out.put("resolvedTable", resolved);
                            out.put("note", "虚谷对象名默认大写，已按 " + resolved + " 查表结构");
                        } else if (rows.isEmpty()) {
                            out.put("note", "未找到表 " + table + " 的列信息"
                                    + ("xugu".equalsIgnoreCase(type) ? "；虚谷对象名区分大小写且默认大写，可试大写表名或先 db_list_tables 确认" : ""));
                        }
                        break;
                    }
                    case "list_schemas": {
                        List<Object> rows = new ArrayList<>();
                        if ("mysql".equalsIgnoreCase(type)) {
                            try (ResultSet rs = conn.getMetaData().getCatalogs()) {
                                while (rs.next()) rows.add(rs.getString("TABLE_CAT"));
                            }
                        } else {
                            try (ResultSet rs = conn.getMetaData().getSchemas()) {
                                while (rs.next()) rows.add(rs.getString("TABLE_SCHEM"));
                            }
                        }
                        out.put("schemas", rows);
                        break;
                    }
                    case "query":
                        runSql(conn, req, out, true);
                        break;
                    case "execute":
                        runSql(conn, req, out, false);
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

    static List<Object> describe(Connection conn, String catalog, String schema, String table) throws SQLException {
        List<Object> rows = new ArrayList<>();
        try (ResultSet rs = conn.getMetaData().getColumns(catalog, schema, table, "%")) {
            while (rs.next()) {
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("name", rs.getString("COLUMN_NAME"));
                m.put("type", rs.getString("TYPE_NAME"));
                m.put("size", rs.getInt("COLUMN_SIZE"));
                m.put("nullable", rs.getInt("NULLABLE") == DatabaseMetaData.columnNullable);
                m.put("default", rs.getString("COLUMN_DEF"));
                rows.add(m);
            }
        }
        return rows;
    }

    static void runSql(Connection conn, Map<String, Object> req, Map<String, Object> out, boolean queryOnly) throws SQLException {
        String sql = str(req.get("sql"), null);
        if (sql == null || sql.trim().isEmpty()) throw new IllegalArgumentException("sql 不能为空");
        String body = normalizeSql(sql);
        if (body.isEmpty()) throw new IllegalArgumentException("sql 不含可执行内容");
        int statements = countStatements(body);
        if (statements > 1) {
            throw new IllegalArgumentException("一次只执行一条语句；检测到 " + statements + " 条。"
                    + "驱动会部分执行后再报错，结果不可控，请拆成多次调用。"
                    + (queryOnly ? "（db_query 只接受单条只读查询）" : "（多语句原子操作不在本工具范围）"));
        }
        if (queryOnly) checkReadOnly(body);
        boolean enforced = false;
        if (queryOnly) {
            try {
                conn.setReadOnly(true);
                enforced = conn.isReadOnly();
            } catch (SQLException ignored) {}
            out.put("readOnlyEnforced", enforced);
            out.put("readOnlyNote", enforced
                    ? "驱动已确认只读模式"
                    : "驱动未确认只读模式，写入拦截由 SQL 预检负责；不要依赖数据库端只读");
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
                int updateCount = ps.getUpdateCount();
                out.put("updateCount", updateCount);
                if (updateCount < 0) {
                    out.put("updateCountNote", "驱动未返回影响行数（DDL 常见）；语句已被数据库接受，可用 db_list_tables / db_describe_table 复核");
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

    /** 去掉注释与结尾分号，保留语句本体。 */
    static String normalizeSql(String sql) {
        String stripped = maskLiterals(sql).trim();
        while (stripped.endsWith(";")) stripped = stripped.substring(0, stripped.length() - 1).trim();
        return stripped;
    }

    /** 把字符串字面量与注释替换为空格，避免误判其中的关键字。 */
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

    /** 拆分标识符与关键字，忽略空白和标点。 */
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

    /** db_query 的只读预检：驱动 setReadOnly 可能不生效，必须在语句层面拦。 */
    static void checkReadOnly(String body) {
        List<String> toks = tokens(body);
        if (toks.isEmpty()) return;
        String first = toks.get(0);
        if (META_KEYWORDS.contains(first)) return;
        if (!READ_KEYWORDS.contains(first)) {
            throw new IllegalArgumentException("db_query 只执行查询语句（" + String.join("/", sorted(READ_KEYWORDS))
                    + " 等），当前语句以 " + first + " 开头；写操作请用 db_execute");
        }
        for (int i = 0; i < toks.size(); i++) {
            String t = toks.get(i);
            if (!WRITE_KEYWORDS.contains(t)) continue;
            if ("UPDATE".equals(t) && i > 0 && "FOR".equals(toks.get(i - 1))) continue;
            throw new IllegalArgumentException("db_query 拒绝写操作：检测到关键字 " + t + "。"
                    + "虚谷等驱动会先执行语句再报错，可能已改动数据；请改用 db_execute，并先确认影响范围");
        }
    }

    static List<String> sorted(Set<String> set) {
        List<String> list = new ArrayList<>(set);
        Collections.sort(list);
        return list;
    }

    /** 驱动抛出的无消息异常（如虚谷只读拦截的 NPE）补上可读说明。 */
    static SQLException enrich(SQLException e, String sql) {
        String msg = e.getMessage();
        if (msg != null && !msg.trim().isEmpty()) return e;
        String first = tokens(sql).isEmpty() ? "" : tokens(sql).get(0);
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
        int maxRows = intVal(req.get("maxRows"), 200);
        if (maxRows < 0) maxRows = 200;
        if (maxRows > MAX_ROWS_LIMIT) {
            throw new IllegalArgumentException("maxRows 上限为 " + MAX_ROWS_LIMIT + "，请分页");
        }
        int lobLimit = intVal(req.get("maxLobChars"), MAX_LOB_CHARS);
        if (lobLimit <= 0) lobLimit = MAX_LOB_CHARS;
        if (lobLimit > MAX_LOB_LIMIT) {
            throw new IllegalArgumentException("maxLobChars 上限为 " + MAX_LOB_LIMIT);
        }
        List<Object> rows = new ArrayList<>();
        boolean truncated = false;
        while (rs.next()) {
            if (rows.size() >= maxRows) {
                truncated = true;
                break;
            }
            List<Object> row = new ArrayList<>();
            for (int i = 1; i <= n; i++) row.add(normalize(rs.getObject(i), lobLimit));
            rows.add(row);
        }
        out.put("columns", cols);
        out.put("rows", rows);
        out.put("rowCount", rows.size());
        out.put("maxRows", maxRows);
        out.put("truncated", truncated);
    }

    static Object normalize(Object v) {
        return normalize(v, MAX_LOB_CHARS);
    }

    static Object normalize(Object v, int lobLimit) {
        if (v == null) return null;
        if (v instanceof java.sql.Timestamp || v instanceof java.sql.Date || v instanceof java.sql.Time) return v.toString();
        if (v instanceof byte[]) return Base64.getEncoder().encodeToString((byte[]) v);
        if (v instanceof BigDecimal) return bigDecimal((BigDecimal) v);
        if (v instanceof Number || v instanceof Boolean || v instanceof String) return v;
        if (v instanceof java.sql.Clob) return readClob((java.sql.Clob) v, lobLimit);
        if (v instanceof java.sql.Blob) return readBlob((java.sql.Blob) v, lobLimit);
        if (v instanceof java.sql.SQLXML) {
            try {
                return ((java.sql.SQLXML) v).getString();
            } catch (Exception e) {
                return "<SQLXML 读取失败：" + e.getMessage() + ">";
            }
        }
        if (v instanceof java.sql.Array) {
            try {
                Object arr = ((java.sql.Array) v).getArray();
                if (arr instanceof Object[]) {
                    List<Object> list = new ArrayList<>();
                    for (Object item : (Object[]) arr) list.add(normalize(item, lobLimit));
                    return list;
                }
                return arr;
            } catch (Exception e) {
                return "<数组读取失败：" + e.getMessage() + ">";
            }
        }
        return String.valueOf(v);
    }

    static String readClob(java.sql.Clob clob, int limit) {
        try {
            long len = clob.length();
            int take = (int) Math.min(len, (long) limit);
            String text = take > 0 ? clob.getSubString(1, take) : "";
            if (len > take) {
                text += "…（CLOB 共 " + len + " 字符，已截断到 " + take + "，可用 maxLobChars 调整）";
            }
            return text;
        } catch (Exception e) {
            // 部分驱动 length() 对大对象失效，退回字符流读取。
            try (Reader reader = clob.getCharacterStream()) {
                if (reader == null) return "";
                StringBuilder b = new StringBuilder();
                char[] buf = new char[8192];
                int read;
                while (b.length() < limit && (read = reader.read(buf)) > 0) {
                    b.append(buf, 0, Math.min(read, limit - b.length()));
                }
                if (reader.read() >= 0) b.append("…（CLOB 已截断，可用 maxLobChars 调整）");
                return b.toString();
            } catch (Exception inner) {
                return "<CLOB 读取失败：" + e.getMessage() + ">";
            }
        }
    }

    static String readBlob(java.sql.Blob blob, int limit) {
        try {
            long len = blob.length();
            int take = (int) Math.min(len, (long) limit);
            byte[] data = blob.getBytes(1, take);
            String encoded = Base64.getEncoder().encodeToString(data);
            if (len > take) {
                encoded += "…（BLOB 共 " + len + " 字节，已截断到 " + take + "，可用 maxLobChars 调整）";
            }
            return encoded;
        } catch (Exception e) {
            return "<BLOB 读取失败：" + e.getMessage() + ">";
        }
    }

    /**
     * 整数型 BigDecimal（COUNT、整型列）在 JS 安全整数范围内返回数字，其余保持字符串。
     * 带小数位的保持字符串，避免丢精度、丢 scale。
     */
    static Object bigDecimal(BigDecimal d) {
        if (d.scale() <= 0) {
            try {
                long value = d.longValueExact();
                if (Math.abs(value) <= 9007199254740991L) return value;
            } catch (ArithmeticException ignored) {}
        }
        return d.toString();
    }

    static String str(Object o, String def) { return o == null ? def : String.valueOf(o); }
    static int intVal(Object o, int def) { try { return o == null ? def : Integer.parseInt(String.valueOf(o)); } catch (Exception e) { return def; } }

    /** 极简 JSON 解析/序列化，避免额外依赖。 */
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
