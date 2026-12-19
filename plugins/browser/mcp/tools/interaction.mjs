/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\interaction.mjs
 * @Description: 点击、输入、下拉、悬停与文件上传
 */

// 点击、输入、下拉、悬停与文件上传。

import { DEEP_FNS, PAGE_NORM_EXPR } from '../core/page-expr.mjs'
import { sleep } from '../core/config.mjs'
import { status } from '../lib/result.mjs'

// 找到元素：非真实点击时直接在页面内点击；真实点击返回坐标。
// target="_blank" 链接的 JS 点击会被弹窗拦截，自动转真实点击。
const MATCH_SUMMARY = `const summary = (el) => ({ tag: el.tagName, text: (el.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 80), href: el.href || (el.closest && el.closest('a') && el.closest('a').href) || '', class: String(el.className || '').slice(0, 60) })`

function clickFindExpr(args, trusted, index) {
  const deep = !!args.deep
  const head = deep ? DEEP_FNS : ''
  if (args.selector) {
    const sel = JSON.stringify(args.selector)
    const list = deep ? `deepCollect(${sel})` : `[...document.querySelectorAll(${sel})]`
    return `(() => {
      ${head}
      ${MATCH_SUMMARY};
      const els = ${list};
      if (!els.length) return { count: 0, matched: null };
      const el = els[${index}] || els[0];
      el.scrollIntoView({ block: 'center' });
      const r = el.getBoundingClientRect();
      const blank = !!(el.closest && el.closest('a[target="_blank"]'));
      if (${trusted} || blank) return { count: els.length, matched: summary(el), x: r.x + r.width / 2, y: r.y + r.height / 2, blank };
      el.click();
      return { count: els.length, matched: summary(el), clicked: true };
    })()`
  }
  const tags = JSON.stringify(args.tags || 'button,a,li,span,div')
  const list = deep ? `deepCollect(${tags})` : `[...document.querySelectorAll(${tags})]`
  return `(() => {
    ${head}
    ${PAGE_NORM_EXPR};
    ${MATCH_SUMMARY};
    const target = norm(${JSON.stringify(args.text)});
    const all = ${list};
    const visible = (e) => e.getClientRects().length > 0;
    const area = (e) => { const r = e.getBoundingClientRect(); return Math.max(1, r.width * r.height) };
    let candidates = all.filter(e => norm(e.innerText) === target && visible(e));
    if (!candidates.length) {
      candidates = all
        .filter(e => norm(e.innerText).includes(target) && visible(e))
        .sort((a, b) => norm(a.innerText).length - norm(b.innerText).length || area(a) - area(b));
    } else {
      candidates.sort((a, b) => area(a) - area(b));
    }
    if (!candidates.length) return { count: 0, matched: null };
    const el = candidates[${index}] || candidates[0];
    el.scrollIntoView({ block: 'center' });
    const r = el.getBoundingClientRect();
    const blank = !!(el.closest && el.closest('a[target="_blank"]'));
    if (${trusted} || blank) return { count: candidates.length, matched: summary(el), x: r.x + r.width / 2, y: r.y + r.height / 2, blank };
    el.click();
    return { count: candidates.length, matched: summary(el), clicked: true };
  })()`
}

export function createInteractionTools(manager, { tabs, nav }) {
  async function click(inst, args) {
    if (args.x !== undefined && args.y !== undefined) {
      await manager.cdp(inst, 'Input.dispatchMouseEvent', { type: 'mousePressed', x: args.x, y: args.y, button: 'left', clickCount: 1 })
      await manager.cdp(inst, 'Input.dispatchMouseEvent', { type: 'mouseReleased', x: args.x, y: args.y, button: 'left', clickCount: 1 })
      return status({ code: 'CLICKED', ok: true }, { x: args.x, y: args.y })
    }
    if (!args.selector && !args.text) throw new Error('click 需要 selector、text 或 x/y')
    const index = Number.isInteger(args.index) ? args.index : 0
    const beforeIds = args.switchNewTab ? await tabs.pageTargetIds(inst) : null
    const found = await manager.evalJs(inst, clickFindExpr(args, !!args.trusted, index))
    const targetInfo = args.selector ? { selector: args.selector } : { text: args.text }
    if (!found || !found.matched) return { result: 'NOT_FOUND', ok: false, found: false, matches: 0, ...targetInfo }
    const base = { result: 'CLICKED', ok: true, found: true, matches: found.count, matched: found.matched, ...targetInfo }
    let switched = null
    if (found.clicked) {
      if (args.switchNewTab) switched = await tabs.attachNewPage(inst, beforeIds)
      const expectFound = await nav.waitExpect(inst, args)
      return { ...base, mode: 'js', ...(switched ? { switched: true, newTargetId: switched.targetId } : {}), ...(expectFound === undefined ? {} : { expectFound }) }
    }
    if (inst.activeFrame) throw new Error('真实点击只支持主页面，先 browser_frame main')
    await manager.cdp(inst, 'Input.dispatchMouseEvent', { type: 'mousePressed', x: found.x, y: found.y, button: 'left', clickCount: 1 })
    await manager.cdp(inst, 'Input.dispatchMouseEvent', { type: 'mouseReleased', x: found.x, y: found.y, button: 'left', clickCount: 1 })
    if (args.switchNewTab) switched = await tabs.attachNewPage(inst, beforeIds)
    const expectFound = await nav.waitExpect(inst, args)
    return {
      ...base,
      mode: 'trusted',
      openedNewTab: !!found.blank,
      ...(switched ? { switched: true, newTargetId: switched.targetId } : {}),
      ...(expectFound === undefined ? {} : { expectFound }),
    }
  }

  async function typeText(inst, args) {
    const { selector, text, clear = true, enter = false, deep = false } = args
    const query = `${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(selector)})`
    const r = await manager.evalJs(inst, `(() => {
      ${deep ? DEEP_FNS : ''}
      const el = ${query};
      if (!el) return { code: 'NOT_FOUND', ok: false };
      const editable = el.isContentEditable || el.getAttribute('contenteditable') === 'true' || el.getAttribute('contenteditable') === '';
      if (editable) {
        el.scrollIntoView({ block: 'center' });
        el.focus();
        if (${clear}) {
          const range = document.createRange();
          range.selectNodeContents(el);
          const sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
        }
        return { code: 'READY', ok: true, editable: true };
      }
      if (el.tagName !== 'INPUT' && el.tagName !== 'TEXTAREA') {
        return { code: 'NOT_EDITABLE', ok: false, hint: '元素既不是输入框也不是 contenteditable' };
      }
      const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
      if (${clear}) setter.call(el, '');
      setter.call(el, ${JSON.stringify(text)});
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return { code: 'TYPED', ok: true, editable: false, value: el.value };
    })()`)
    if (r.ok && r.editable) {
      await manager.frameSend(inst, 'Input.insertText', { text })
    }
    if (enter) {
      await manager.frameSend(inst, 'Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r' })
      await manager.frameSend(inst, 'Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
    }
    let actual = r.editable
      ? await manager.evalJs(inst, `(() => { const el = ${query}; return el ? (el.innerText || el.textContent || '') : '' })()`)
      : r.value
    if (r.editable) actual = actual.replace(/[\u200B-\u200D\uFEFF]/g, '')
    const expectFound = await nav.waitExpect(inst, args)
    return { ...status(r), ...(actual === undefined ? {} : { text: actual }), ...(expectFound === undefined ? {} : { expectFound }) }
  }

  async function selectOption(inst, labelText, optionText, selector, deep = false) {
    const head = deep ? DEEP_FNS : ''
    const q = deep ? 'deepQuery' : 'document.querySelector'
    const collect = deep ? 'deepCollect' : '((s) => [...document.querySelectorAll(s)])'
    const open = await manager.evalJs(inst, `(() => {
      ${head}
      ${PAGE_NORM_EXPR};
      const normLower = (s) => norm(s).toLowerCase();
      let trigger=null;
      if (${JSON.stringify(selector || '')}) trigger=${q}(${JSON.stringify(selector || '')});
      if (!trigger) {
        const labels=${collect}('label,th,dt,span,div')
          .filter(e=>e.offsetParent!==null && normLower(e.innerText)===normLower(${JSON.stringify(labelText)}));
        const label=labels[0];
        if (label) {
          const scope=label.closest('label,.form-item,.field,.field-wrap,tr,td,div')||document;
          trigger=scope.querySelector('select,[role=combobox],[aria-haspopup=listbox],[aria-haspopup=true],input:not([type=hidden]),button');
        }
        if (!trigger) trigger=${q}('select,[role=combobox]');
      }
      if (!trigger) return { code: 'NO_TRIGGER', ok: false };
      if (trigger.tagName==='SELECT') {
        const opt=[...trigger.options].find(o=>normLower(o.textContent)===normLower(${JSON.stringify(optionText)}));
        if (!opt) return { code: 'NO_OPTION', ok: false };
        trigger.value=opt.value;
        trigger.dispatchEvent(new Event('input',{bubbles:true}));
        trigger.dispatchEvent(new Event('change',{bubbles:true}));
        return { code: 'SELECTED_NATIVE', ok: true };
      }
      trigger.scrollIntoView({block:'center'});
      trigger.click();
      return { code: 'OPEN', ok: false };
    })()`)
    if (open.code === 'SELECTED_NATIVE') return status(open, { labelText, optionText })
    if (open.code !== 'OPEN') return status(open, { labelText, optionText })
    await sleep(700)
    manager.ensureOpen(inst)
    const picked = await manager.evalJs(inst, `(() => {
      ${head}
      ${PAGE_NORM_EXPR};
      const target=norm(${JSON.stringify(optionText)});
      const cands=${collect}('[role=option],li,option,[data-value],.option,.dropdown-item,.select-option')
        .filter(e=>e.offsetParent!==null);
      let el=cands.find(e=>norm(e.innerText)===target);
      if(!el) el=cands.find(e=>norm(e.innerText).includes(target));
      if(!el) return { code: 'NO_OPTION', ok: false };
      el.scrollIntoView({block:'center'});
      el.click();
      return { code: 'SELECTED', ok: true };
    })()`)
    return status(picked, { labelText, optionText })
  }

  async function hover(inst, args) {
    if (args.x !== undefined && args.y !== undefined) {
      await manager.frameSend(inst, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x: args.x, y: args.y })
      return { ok: true, x: args.x, y: args.y }
    }
    const deep = !!args.deep
    const head = deep ? DEEP_FNS : ''
    const q = deep ? 'deepQuery' : 'document.querySelector'
    let findExpr
    let dispatchExpr
    if (args.selector) {
      const sel = JSON.stringify(args.selector)
      findExpr = `(() => { ${head}; const el=${q}(${sel}); if(!el) return {found:false}; el.scrollIntoView({block:'center'}); const r=el.getBoundingClientRect(); return {found:true,x:r.x+r.width/2,y:r.y+r.height/2} })()`
      dispatchExpr = `(() => { ${head}; const el=${q}(${sel}); if(!el) return false; for (const t of ['mouseover','mouseenter','mousemove']) el.dispatchEvent(new MouseEvent(t,{bubbles:t!=='mouseenter'})); return true })()`
    } else if (args.text) {
      const tags = JSON.stringify(args.tags || 'button,a,li,span,div')
      findExpr = `(() => { ${head}; ${PAGE_NORM_EXPR};
        const target = norm(${JSON.stringify(args.text)});
        const els = ${deep ? `deepCollect(${tags})` : `[...document.querySelectorAll(${tags})]`};
        let el = els.find(e => norm(e.innerText) === target);
        if (!el) el = els.find(e => norm(e.innerText).includes(target) && e.offsetParent !== null);
        if (!el) return {found:false};
        el.scrollIntoView({ block: 'center' });
        const r = el.getBoundingClientRect();
        return { found: true, x: r.x + r.width / 2, y: r.y + r.height / 2 };
      })()`
      dispatchExpr = `(() => { ${head}; ${PAGE_NORM_EXPR};
        const target = norm(${JSON.stringify(args.text)});
        const els = ${deep ? `deepCollect(${tags})` : `[...document.querySelectorAll(${tags})]`};
        let el = els.find(e => norm(e.innerText) === target);
        if (!el) el = els.find(e => norm(e.innerText).includes(target) && e.offsetParent !== null);
        if (!el) return false;
        for (const t of ['mouseover','mouseenter','mousemove']) el.dispatchEvent(new MouseEvent(t,{bubbles:t!=='mouseenter'}));
        return true;
      })()`
    } else {
      throw new Error('hover 需要 selector、text 或 x/y')
    }
    const pos = await manager.evalJs(inst, findExpr)
    if (!pos?.found) return { ok: false, found: false }
    if (inst.activeFrame) {
      await manager.evalJs(inst, dispatchExpr)
      return { ok: true, found: true, mode: 'js' }
    }
    await manager.cdp(inst, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x: pos.x, y: pos.y })
    return { ok: true, found: true, x: pos.x, y: pos.y }
  }

  async function uploadFile(inst, selector, filePath, deep = false) {
    const obj = await manager.evalJs(inst, `(() => { ${deep ? DEEP_FNS : ''}; return ${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(selector)}) })()`, false)
    if (!obj || !obj.objectId) throw new Error('文件输入框未找到：' + selector)
    await manager.frameSend(inst, 'DOM.setFileInputFiles', { files: [filePath], objectId: obj.objectId })
    return { ok: true, selector, filePath }
  }

  return { click, typeText, selectOption, hover, uploadFile }
}
