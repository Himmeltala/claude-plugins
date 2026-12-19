/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\core\page-expr.mjs
 * @Description: 注入页面的公共 DOM 表达式片段
 */

// 注入到页面里的公共表达式片段：只含字符串常量，不依赖 Node 状态。

// 页面内共用的空白归一化，多处定位逻辑复用同一份实现。
export const PAGE_NORM_EXPR = `const norm = (s) => (s || '').replace(/\\s+/g, '')`

// 递归穿透 shadowRoot 查找；deep=true 时替代 document.querySelector。
export const DEEP_FNS = `
  const deepQuery = (sel) => {
    const walk = (root) => {
      const hit = root.querySelector(sel);
      if (hit) return hit;
      for (const el of root.querySelectorAll('*')) {
        if (el.shadowRoot) { const found = walk(el.shadowRoot); if (found) return found }
      }
      return null;
    };
    return walk(document);
  };
  const deepCollect = (sel) => {
    const out = [];
    const walk = (root) => {
      out.push(...root.querySelectorAll(sel));
      for (const el of root.querySelectorAll('*')) if (el.shadowRoot) walk(el.shadowRoot);
    };
    walk(document);
    return out;
  };
`

// 元素存在、可见、隐藏、消失四种等待共用的可见性判断。
export const VIS_EXPR = `const vis = (el) => { if (!el) return false; const s = getComputedStyle(el); return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length) && s.visibility !== 'hidden' && s.display !== 'none' }`
