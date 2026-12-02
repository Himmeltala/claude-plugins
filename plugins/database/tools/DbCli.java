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
 * @version 0.2.4
 */
public class DbCli {
    static final int MAX_ROWS_LIMIT = 5000;

    static String buildUrl(Map<String, Object> req) {
        String url = str(req.get("url"), null);
        if (url != null) return url;
        String type = str(req.get("type"), "mysql");
        if ("xugu".equalsIgnoreCase(type)) {
            return "jdbc:xugu://" + str(req.get("host"), "127.0.0.1") + ":" + str(req.get("port"), "5138")
                    + "/" + str(req.get("database"), "") + "?char_set=utf8";
        }
        return "jdbc:mysql://" + str(req.get("host"), "127.0.0.1") + ":" + str(req.get("port"), "3306")
                + "/" + str(req.get("database"), "")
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
                        break;
                    }
                    case "describe_table": {
                        List<Object> rows = new ArrayList<>();
                        String table = str(req.get("table"), null);
                        if (table == null || table.trim().isEmpty()) {
                            throw new IllegalArgumentException("table 不能为空");
                        }
                        String schema = str(req.get("schema"), null);
                        String catalog = "mysql".equalsIgnoreCase(type) ? str(req.get("database"), null) : null;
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
                        out.put("columns", rows);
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
            out.put("error", e.getClass().getSimpleName() + ": " + e.getMessage());
        }
        System.out.write(Json.stringify(out).getBytes("UTF-8"));
        System.out.flush();
    }

    static void runSql(Connection conn, Map<String, Object> req, Map<String, Object> out, boolean queryOnly) throws SQLException {
        String sql = str(req.get("sql"), null);
        if (sql == null || sql.trim().isEmpty()) throw new IllegalArgumentException("sql 不能为空");
        if (queryOnly) {
            boolean enforced = false;
            try {
                conn.setReadOnly(true);
                enforced = true;
            } catch (SQLException ignored) {}
            out.put("readOnlyEnforced", enforced);
        }
        List<Object> params = (List<Object>) req.get("params");
        try (PreparedStatement ps = conn.prepareStatement(sql)) {
            if (params != null) {
                for (int i = 0; i < params.size(); i++) ps.setObject(i + 1, params.get(i));
            }
            if (queryOnly) {
                try (ResultSet rs = ps.executeQuery()) {
                    writeResultSet(rs, req, out);
                }
                return;
            }
            boolean hasRs = ps.execute();
            if (hasRs) {
                try (ResultSet rs = ps.getResultSet()) {
                    writeResultSet(rs, req, out);
                }
            } else {
                out.put("updateCount", ps.getUpdateCount());
            }
        }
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
        List<Object> rows = new ArrayList<>();
        boolean truncated = false;
        while (rs.next()) {
            if (rows.size() >= maxRows) {
                truncated = true;
                break;
            }
            List<Object> row = new ArrayList<>();
            for (int i = 1; i <= n; i++) row.add(normalize(rs.getObject(i)));
            rows.add(row);
        }
        out.put("columns", cols);
        out.put("rows", rows);
        out.put("rowCount", rows.size());
        out.put("maxRows", maxRows);
        out.put("truncated", truncated);
    }

    static Object normalize(Object v) {
        if (v == null) return null;
        if (v instanceof java.sql.Timestamp || v instanceof java.sql.Date || v instanceof java.sql.Time) return v.toString();
        if (v instanceof byte[]) return Base64.getEncoder().encodeToString((byte[]) v);
        if (v instanceof BigDecimal) return v.toString();
        if (v instanceof Number || v instanceof Boolean || v instanceof String) return v;
        return String.valueOf(v);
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
