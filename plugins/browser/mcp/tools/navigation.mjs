/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:39:07
 * @FilePath: \plugins\browser\mcp\tools\navigation.mjs
 * @Description: 导航、等待、按键、分页与滚动
 */

// 导航、等待、按键与滚动。依赖 manager 的页面执行能力。

import { DEFAULT_WAIT_MS, DEFAULT_TIMEOUT_MS, sleep } from '../core/config.mjs'
import { DEEP_FNS, VIS_EXPR } from '../core/page-expr.mjs'

function deepTextExpr() {
  return `(() => {
    const out = [];
    const walk = (root) => {
      out.push(root.textContent || '');
      for (const el of root.querySelectorAll('*')) if (el.shadowRoot) walk(el.shadowRoot);
    };
    walk(document);
    return out.join('\\n');
  })()`
}

const KEY_MAP = {
  enter: { key: 'Enter', code: 'Enter', vk: 13 },
  escape: { key: 'Escape', code: 'Escape', vk: 27 },
  esc: { key: 'Escape', code: 'Escape', vk: 27 },
  tab: { key: 'Tab', code: 'Tab', vk: 9 },
  backspace: { key: 'Backspace', code: 'Backspace', vk: 8 },
  delete: { key: 'Delete', code: 'Delete', vk: 46 },
  space: { key: ' ', code: 'Space', vk: 32, text: ' ' },
  arrowup: { key: 'ArrowUp', code: 'ArrowUp', vk: 38 },
  arrowdown: { key: 'ArrowDown', code: 'ArrowDown', vk: 40 },
  arrowleft: { key: 'ArrowLeft', code: 'ArrowLeft', vk: 37 },
  arrowright: { key: 'ArrowRight', code: 'ArrowRight', vk: 39 },
  home: { key: 'Home', code: 'Home', vk: 36 },
  end: { key: 'End', code: 'End', vk: 35 },
  pageup: { key: 'PageUp', code: 'PageUp', vk: 33 },
  pagedown: { key: 'PageDown', code: 'PageDown', vk: 34 },
}

// Shift 结合数字时，浏览器里得到的是上档符号。
const SHIFTED_SYMBOLS = {
  '1': '!', '2': '@', '3': '#', '4': '$', '5': '%', '6': '^', '7': '&', '8': '*', '9': '(', '0': ')',
  '-': '_', '=': '+', '[': '{', ']': '}', ';': ':', "'": '"', ',': '<', '.': '>', '/': '?', '`': '~', '\\': '|',
}

export function parseChord(chord) {
  if (typeof chord !== 'string' || !chord.trim()) throw new Error('key 不能为空')
  const parts = chord.split('+').map((s) => s.trim()).filter(Boolean)
  if (!parts.length) throw new Error('不支持的按键：' + chord)
  const main = parts.pop()
  let modifiers = 0
  for (const part of parts) {
    const l = part.toLowerCase()
    if (l === 'ctrl' || l === 'control') modifiers |= 2
    else if (l === 'alt') modifiers |= 1
    else if (l === 'shift') modifiers |= 8
    else if (l === 'meta' || l === 'cmd' || l === 'win') modifiers |= 4
    else throw new Error('不支持的修饰键：' + part)
  }
  const named = KEY_MAP[main.toLowerCase()]
  if (named) {
    const withText = named.text && !(modifiers & 7)
    return { key: named.key, code: named.code, vk: named.vk, modifiers, ...(withText ? { text: named.text } : {}) }
  }
  if (main.length === 1) {
    const upper = main.toUpperCase()
    const isLetter = /[A-Za-z]/.test(main)
    const isDigit = /[0-9]/.test(main)
    const commandMod = !!(modifiers & (1 | 2 | 4))
    let key = main
    let text = commandMod ? undefined : main
    if (modifiers & 8) {
      if (isLetter) {
        key = upper
        text = commandMod ? undefined : upper
      } else if (SHIFTED_SYMBOLS[main]) {
        key = SHIFTED_SYMBOLS[main]
        text = commandMod ? undefined : key
      }
    }
    const code = isLetter ? `Key${upper}` : (isDigit ? `Digit${main}` : '')
    return { key, code, vk: upper.charCodeAt(0), modifiers, ...(text ? { text } : {}) }
  }
  throw new Error('不支持的按键：' + main)
}

export function createNavigationTools(manager) {
  async function waitForText(inst, text, timeoutMs = DEFAULT_TIMEOUT_MS, deep = false) {
    const end = Date.now() + timeoutMs
    while (Date.now() < end) {
      const t = await manager.evalJs(inst, deep ? deepTextExpr() : 'document.body ? document.body.innerText : ""')
      if (t && t.includes(text)) return true
      await sleep(deep ? 300 : 500)
    }
    return false
  }

  async function waitForState(inst, selector, state, timeoutMs = DEFAULT_TIMEOUT_MS, deep = false) {
    const sel = JSON.stringify(selector)
    const q = deep ? 'deepQuery' : 'document.querySelector'
    const checks = {
      attached: `!!${q}(${sel})`,
      detached: `!${q}(${sel})`,
      visible: `vis(${q}(${sel}))`,
      hidden: `!vis(${q}(${sel}))`,
    }
    const expr = `(() => { ${deep ? DEEP_FNS : ''}; ${VIS_EXPR}; return ${checks[state] || 'false'} })()`
    const end = Date.now() + timeoutMs
    while (Date.now() < end) {
      if (await manager.evalJs(inst, expr)) return true
      await sleep(200)
    }
    return false
  }

  async function waitForTextGone(inst, text, timeoutMs = DEFAULT_TIMEOUT_MS, deep = false) {
    const end = Date.now() + timeoutMs
    while (Date.now() < end) {
      const t = await manager.evalJs(inst, deep ? deepTextExpr() : 'document.body ? document.body.innerText : ""')
      if (!t || !t.includes(text)) return true
      await sleep(300)
    }
    return false
  }

  // 操作后等待：文本出现或选择器出现，超时返回 false，不抛错。
  async function waitExpect(inst, args) {
    if (!args.expectText && !args.expectSelector) return undefined
    const timeoutMs = args.expectTimeoutMs ?? 5000
    const end = Date.now() + timeoutMs
    while (Date.now() < end) {
      if (args.expectSelector) {
        const expr = `(() => { ${args.deep ? DEEP_FNS : ''}; return !!${args.deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.expectSelector)}) })()`
        if (await manager.evalJs(inst, expr)) return true
      }
      if (args.expectText) {
        const text = args.deep
          ? await manager.evalJs(inst, deepTextExpr())
          : await manager.evalJs(inst, 'document.body ? document.body.innerText : ""')
        if (text && text.includes(args.expectText)) return true
      }
      await sleep(200)
    }
    return false
  }

  async function navigate(inst, url, waitMs = DEFAULT_WAIT_MS, readyText = null, timeoutMs = DEFAULT_TIMEOUT_MS) {
    await manager.leaveFrame(inst)
    // 慢页面可能让 Page.navigate 长时间不返回；超时后停止加载并返回状态。
    let timedOut = false
    const nav = manager.cdp(inst, 'Page.navigate', { url }).catch(() => null)
    await Promise.race([nav, sleep(timeoutMs).then(() => { timedOut = true })])
    if (timedOut) {
      try { await manager.cdp(inst, 'Page.stopLoading', {}) } catch {}
    }
    await sleep(waitMs)
    manager.ensureOpen(inst)
    await manager.refreshFrameTree(inst)
    // 等待超时不抛错，结果通过返回值表达。
    const readyTextFound = readyText ? await waitForText(inst, readyText, DEFAULT_TIMEOUT_MS) : null
    return {
      ok: true,
      url,
      path: await manager.evalJs(inst, 'location.pathname + location.search'),
      title: await manager.evalJs(inst, 'document.title'),
      readyTextFound,
      timedOut,
    }
  }

  async function pressKey(inst, args) {
    const spec = parseChord(args.key)
    if (args.selector) {
      const deep = !!args.deep
      const focused = await manager.evalJs(inst, `(() => { ${deep ? DEEP_FNS : ''}; const el=${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)}); if(!el) return false; el.focus(); return true })()`)
      if (!focused) throw new Error('元素不存在：' + args.selector)
    }
    const text = args.text !== undefined ? args.text : spec.text
    await manager.frameSend(inst, 'Input.dispatchKeyEvent', {
      type: 'keyDown', key: spec.key, code: spec.code, windowsVirtualKeyCode: spec.vk, modifiers: spec.modifiers,
      ...(text ? { text } : {}),
    })
    await manager.frameSend(inst, 'Input.dispatchKeyEvent', {
      type: 'keyUp', key: spec.key, code: spec.code, windowsVirtualKeyCode: spec.vk, modifiers: spec.modifiers,
    })
    return { ok: true, key: spec.key, modifiers: spec.modifiers }
  }

  async function nextPage(inst) {
    const r = await manager.evalJs(inst, `(() => {
      const norm = (s) => (s || '').replace(/\\s+/g, '');
      const cands=[...document.querySelectorAll('[aria-label],[title],button,a,[role=button],.pagination-next,.next,.pager-next')];
      const isNext=e=>{
        const s=(e.getAttribute('aria-label')||'')+' '+(e.getAttribute('title')||'')+' '+(e.className||'')+' '+(e.innerText||'');
        return /下一页|下页|next|›|»|^\\s*>\\s*$/.test(s);
      };
      const el=cands.find(e=>e.offsetParent!==null && !e.disabled && e.getAttribute('aria-disabled')!=='true' && isNext(e));
      if(!el) return { code: 'NOT_FOUND', ok: false };
      el.scrollIntoView({block:'center'});
      el.click();
      return { code: 'CLICKED', ok: true };
    })()`)
    await sleep(1500)
    manager.ensureOpen(inst)
    return { result: r.code, ok: r.ok, found: r.ok }
  }

  async function waitForResponse(inst, args = {}) {
    const timeoutMs = args.timeoutMs ?? DEFAULT_TIMEOUT_MS
    const match = (r) => (!args.urlContains || r.url.includes(args.urlContains))
      && (args.status === undefined || r.status === args.status)
    const scan = () => {
      for (let i = inst.responses.length - 1; i >= 0; i--) if (match(inst.responses[i])) return inst.responses[i]
      return null
    }
    const hit = scan()
    if (hit) return { ok: true, ...hit }
    const end = Date.now() + timeoutMs
    while (Date.now() < end) {
      if (inst.closed) throw new Error('实例已关闭')
      await sleep(200)
      const found = scan()
      if (found) return { ok: true, ...found }
    }
    const recent = inst.responses.slice(-5).map((r) => `${r.status} ${r.url}`).join('、') || '无'
    throw new Error(`等待接口响应超时（最近：${recent}）`)
  }

  async function scroll(inst, args) {
    if (args.selector) {
      const deep = !!args.deep
      const r = await manager.evalJs(inst, `(() => { ${deep ? DEEP_FNS : ''}; const el=${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)}); if(!el) return { code: 'NOT_FOUND', ok: false }; el.scrollIntoView({block:'center'}); return { code: 'SCROLLED', ok: true }; })()`)
      return { result: r.code, ok: r.ok, found: r.ok, selector: args.selector }
    }
    await manager.evalJs(inst, `window.scrollBy(${args.x || 0}, ${args.y || 0})`)
    return { ok: true }
  }

  return { navigate, waitForText, waitForState, waitForTextGone, waitExpect, pressKey, nextPage, waitForResponse, scroll, deepTextExpr }
}
