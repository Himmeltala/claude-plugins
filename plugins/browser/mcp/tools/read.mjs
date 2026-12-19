/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\read.mjs
 * @Description: 页面文本、JS、元素列表与控制台读取
 */

// 页面读取：文本、JS、元素列表与控制台。

import { DEFAULT_EVAL_MAX_CHARS } from '../core/config.mjs'
import { DEEP_FNS } from '../core/page-expr.mjs'

// 大对象或大文本先截断，避免把整页 localStorage 塞进模型上下文。
function clampEvalResult(value, maxChars) {
  if (!maxChars || maxChars <= 0) return value
  const text = typeof value === 'string' ? value : JSON.stringify(value)
  if (text === undefined || text.length <= maxChars) return value
  return {
    truncated: true,
    originalLength: text.length,
    maxChars,
    preview: text.slice(0, maxChars),
  }
}

export function createReadTools(manager) {
  async function text(inst, args) {
    let value
    if (args.selector) {
      const deep = !!args.deep
      value = await manager.evalJs(inst, `(() => { ${deep ? DEEP_FNS : ''}; const el=${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)}); return el?el.innerText:null })()`)
    } else {
      value = await manager.evalJs(inst, 'document.body ? document.body.innerText : ""')
    }
    const maxChars = args.maxChars ?? 20000
    if (typeof value === 'string' && maxChars > 0 && value.length > maxChars) {
      return `${value.slice(0, maxChars)}\n…[已截断：共 ${value.length} 字符]`
    }
    return value
  }

  async function evaluate(inst, args) {
    return clampEvalResult(await manager.evalJs(inst, args.expression), args.maxChars ?? DEFAULT_EVAL_MAX_CHARS)
  }

  async function findElements(inst, args = {}) {
    if (!args.selector) throw new Error('selector 不能为空')
    const deep = !!args.deep
    const limit = args.limit ?? 20
    const list = deep ? `deepCollect(${JSON.stringify(args.selector)})` : `[...document.querySelectorAll(${JSON.stringify(args.selector)})]`
    const result = await manager.evalJs(inst, `(() => {
      ${deep ? DEEP_FNS : ''}
      const all = ${list};
      return {
        total: all.length,
        elements: all.slice(0, ${limit}).map((el) => {
          const r = el.getBoundingClientRect();
          return {
            tag: el.tagName,
            text: (el.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 120),
            href: el.href || (el.closest && el.closest('a') && el.closest('a').href) || '',
            className: String(el.className || '').slice(0, 80),
            visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length),
            rect: { x: r.x, y: r.y, w: r.width, h: r.height },
          };
        }),
      };
    })()`)
    return { ok: true, total: result.total, elements: result.elements }
  }

  function consoleLog(inst, args = {}) {
    if ((args.action || 'list') === 'clear') {
      inst.console.length = 0
      return { ok: true, cleared: true }
    }
    const limit = args.limit ?? 50
    return { ok: true, total: inst.console.length, entries: inst.console.slice(-limit) }
  }

  return { text, evaluate, findElements, consoleLog }
}
