import java.math.BigDecimal;
import java.sql.Clob;
import java.sql.Blob;
import java.sql.SQLXML;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;

/**
 * 结果值归一化与参数解析：与数据库方言无关，只依赖 JDBC 标准类型。
 *
 * @author zhengrenfu
 * @since 2026-12-04
 * @version 0.3.1
 */
public final class Support {
    /** 单次返回的 LOB 字符/字节上限，超出截断并标记。 */
    public static final int MAX_LOB_CHARS = 100000;
    /** maxLobChars 的硬上限，避免一次把超大对象整个读进内存。 */
    public static final int MAX_LOB_LIMIT = 1000000;

    private Support() {
    }

    public static Object normalize(Object v) {
        return normalize(v, MAX_LOB_CHARS);
    }

    public static Object normalize(Object v, int lobLimit) {
        if (v == null) return null;
        if (v instanceof java.sql.Timestamp || v instanceof java.sql.Date || v instanceof java.sql.Time) return v.toString();
        if (v instanceof byte[]) return Base64.getEncoder().encodeToString((byte[]) v);
        if (v instanceof BigDecimal) return bigDecimal((BigDecimal) v);
        if (v instanceof Number || v instanceof Boolean || v instanceof String) return v;
        if (v instanceof Clob) return readClob((Clob) v, lobLimit);
        if (v instanceof Blob) return readBlob((Blob) v, lobLimit);
        if (v instanceof SQLXML) {
            try {
                return ((SQLXML) v).getString();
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

    /**
     * 整数型 BigDecimal（COUNT、整型列）在 JS 安全整数范围内返回数字，其余保持字符串。
     * 带小数位的保持字符串，避免丢精度、丢 scale。
     */
    public static Object bigDecimal(BigDecimal d) {
        if (d.scale() <= 0) {
            try {
                long value = d.longValueExact();
                if (Math.abs(value) <= 9007199254740991L) return value;
            } catch (ArithmeticException ignored) {}
        }
        return d.toString();
    }

    public static String readClob(Clob clob, int limit) {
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
            try (java.io.Reader reader = clob.getCharacterStream()) {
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

    public static String readBlob(Blob blob, int limit) {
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

    public static String str(Object o, String def) { return o == null ? def : String.valueOf(o); }

    public static int intVal(Object o, int def) {
        try {
            return o == null ? def : Integer.parseInt(String.valueOf(o));
        } catch (Exception e) {
            return def;
        }
    }
}
