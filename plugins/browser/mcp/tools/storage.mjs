/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\storage.mjs
 * @Description: cookie、localStorage 与登录态存取
 */

// 登录态与 cookie：保存、加载、写入 localStorage/sessionStorage。

import fsp from 'node:fs/promises'
import path from 'node:path'

import { DEFAULT_TIMEOUT_MS, DEFAULT_WAIT_MS, sleep } from '../core/config.mjs'

function normalizeCookie(raw) {
  const cookie = {
    name: raw.name,
    value: raw.value,
    domain: raw.domain,
    path: raw.path || '/',
    secure: !!raw.secure,
    httpOnly: !!raw.httpOnly,
  }
  if (typeof raw.expires === 'number' && raw.expires > 0) cookie.expires = raw.expires
  if (raw.sameSite && raw.sameSite !== 'None') cookie.sameSite = raw.sameSite
  return cookie
}

export function createStorageTools(manager, { nav }) {
  async function saveStorage(inst, file) {
    const target = path.resolve(file)
    const cookies = (await manager.send('Storage.getCookies', { browserContextId: inst.contextId }, null, inst.id)).cookies || []
    const storage = await manager.evalMain(inst, `(() => ({
      url: location.href,
      origin: location.origin,
      localStorage: Object.fromEntries(Object.entries(localStorage)),
      sessionStorage: Object.fromEntries(Object.entries(sessionStorage)),
    }))()`)
    await fsp.mkdir(path.dirname(target), { recursive: true })
    await fsp.writeFile(target, JSON.stringify({ savedAt: new Date().toISOString(), cookies, ...storage }, null, 2), { mode: 0o600 })
    return {
      ok: true,
      path: target,
      url: storage.url,
      cookies: cookies.length,
      localStorageKeys: Object.keys(storage.localStorage || {}).length,
      sessionStorageKeys: Object.keys(storage.sessionStorage || {}).length,
    }
  }

  async function loadStorage(inst, file, url = null, timeoutMs = DEFAULT_TIMEOUT_MS) {
    const target = path.resolve(file)
    const state = JSON.parse(await fsp.readFile(target, 'utf8'))
    const cookies = (state.cookies || []).map(normalizeCookie)
    if (cookies.length) await manager.send('Storage.setCookies', { cookies, browserContextId: inst.contextId }, null, inst.id)
    const targetUrl = url || state.url
    if (targetUrl) await nav.navigate(inst, targetUrl, DEFAULT_WAIT_MS, null, timeoutMs)
    const origin = await manager.evalMain(inst, 'location.origin')
    if (!state.origin || origin !== state.origin) {
      return { ok: false, path: target, url: targetUrl, rebuilt: false, error: `当前页面 origin 与保存时不一致：${origin} != ${state.origin}` }
    }
    await manager.evalMain(inst, `(() => {
      const local = ${JSON.stringify(state.localStorage || {})};
      const session = ${JSON.stringify(state.sessionStorage || {})};
      for (const [k, v] of Object.entries(local)) localStorage.setItem(k, v);
      for (const [k, v] of Object.entries(session)) sessionStorage.setItem(k, v);
    })()`)
    await manager.cdp(inst, 'Page.reload', { ignoreCache: false })
    await sleep(DEFAULT_WAIT_MS)
    manager.ensureOpen(inst)
    return {
      ok: true,
      path: target,
      url: targetUrl,
      cookies: cookies.length,
      localStorageKeys: Object.keys(state.localStorage || {}).length,
      sessionStorageKeys: Object.keys(state.sessionStorage || {}).length,
    }
  }

  async function cookieTool(inst, args = {}) {
    const action = args.action || 'list'
    if (action === 'list') {
      const { cookies } = await manager.send('Storage.getCookies', { browserContextId: inst.contextId }, null, inst.id)
      let list = cookies
      if (args.name) list = list.filter((c) => c.name === args.name)
      if (args.domain) list = list.filter((c) => c.domain.includes(args.domain))
      return { ok: true, cookies: list }
    }
    if (action === 'set') {
      const domain = args.domain || (args.url ? new URL(args.url).hostname : null)
      if (!args.name || args.value === undefined || !domain) throw new Error('set 需要 name、value 与 domain 或 url')
      const cookie = {
        name: args.name,
        value: args.value,
        domain,
        path: args.path || '/',
        secure: !!args.secure,
        httpOnly: !!args.httpOnly,
      }
      if (args.expires) cookie.expires = args.expires
      if (args.sameSite) cookie.sameSite = args.sameSite
      await manager.send('Storage.setCookies', { cookies: [cookie], browserContextId: inst.contextId }, null, inst.id)
      return { ok: true, name: cookie.name, domain, path: cookie.path }
    }
    if (action === 'delete') {
      if (!args.name) throw new Error('delete 需要 name')
      const { cookies } = await manager.send('Storage.getCookies', { browserContextId: inst.contextId }, null, inst.id)
      const normDomain = (d) => (d || '').replace(/^\./, '')
      const hits = cookies.filter((c) => c.name === args.name
        && (!args.domain || normDomain(c.domain) === normDomain(args.domain))
        && (!args.path || c.path === args.path))
      for (const c of hits) await manager.cdp(inst, 'Network.deleteCookies', { name: c.name, domain: c.domain, path: c.path })
      return { ok: true, name: args.name, deleted: hits.length }
    }
    if (action === 'clear') {
      const { cookies } = await manager.send('Storage.getCookies', { browserContextId: inst.contextId }, null, inst.id)
      for (const c of cookies) await manager.cdp(inst, 'Network.deleteCookies', { name: c.name, domain: c.domain, path: c.path })
      return { ok: true, cleared: cookies.length }
    }
    throw new Error('action 需要 list、set、delete 或 clear')
  }

  async function setStorage(inst, args) {
    const store = args.type === 'local' ? 'localStorage' : 'sessionStorage'
    await manager.evalMain(inst, `${store}.setItem(${JSON.stringify(args.key)}, ${JSON.stringify(args.value)})`)
    return { ok: true, type: args.type, key: args.key }
  }

  return { saveStorage, loadStorage, cookieTool, setStorage }
}
