// 工具结果归一：页面脚本返回 code 与 ok，工具结果统一带 ok / found / result。

export function status(r, extra = {}) {
  return { result: r.code, ok: r.ok, found: r.ok, ...extra }
}
