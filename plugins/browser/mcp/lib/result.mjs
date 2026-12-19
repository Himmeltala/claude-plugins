/*
 * @Author: Himmeltala
 * @Date: 2026-12-19 11:14:28
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\lib\result.mjs
 * @Description: 工具结果字段归一
 */

// 工具结果归一：页面脚本返回 code 与 ok，工具结果统一带 ok / found / result。

export function status(r, extra = {}) {
  return { result: r.code, ok: r.ok, found: r.ok, ...extra }
}
