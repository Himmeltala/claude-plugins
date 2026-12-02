#!/usr/bin/env node
/*
 * @Author: zhengrenfu
 * @Date: 2026-11-27 15:48:35
 * @LastEditors: zhengrenfu
 * @LastEditTime: 2026-11-27 15:48:35
 * @FilePath: \plugins\testing\mcp\browser-server.mjs
 * @Description: 无头浏览器 MCP 服务，提供导航、点击、输入、下拉、翻页、截图、上传与存储写入工具。
 */
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import fsp from 'node:fs/promises'
import net from 'node:net'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'

const CHROMIUM = process.env.CHROMIUM_BIN || '/usr/bin/chromium'
const PROFILE = process.env.BROWSER_PROFILE || '/tmp/claude-browser-profile'
const DEBUG_PORT = Number(process.env.BROWSER_PORT || 9444)
const PROBE_HOSTS = ['127.0.0.1', '[::1]']
const DEFAULT_WAIT_MS = 2000
const DEFAULT_TIMEOUT_MS = 30000
const DEFAULT_NAV_TIMEOUT_MS = 30000
const DEFAULT_EVAL_MAX_CHARS = 20000
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// 版本号只认插件清单，避免与 serverInfo 各写一份后漂移。
const PLUGIN_VERSION = (() => {
  try {
    const file = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../.claude-plugin/plugin.json')
    return JSON.parse(fs.readFileSync(file, 'utf8')).version || '0.1.0'
  } catch {
    return '0.1.0'
  }
})()

const SEND_TIMEOUT_MS = 60000

let proc = null
let ws = null
let sessionId = null
let targetId = null
let viewport = { width: 1440, height: 900 }
let seq = 0
const pending = new Map()

// 通道断开时回收全部未结算命令，避免调用方永久挂起。
function failPending(err) {
  for (const { rej } of pending.values()) rej(err)
  pending.clear()
}

async function connectWs(url) {
  const sock = new WebSocket(url)
  ws = sock
  await new Promise((res, rej) => { sock.onopen = res; sock.onerror = rej })
  sock.onmessage = (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id && pending.has(msg.id)) {
      const { res, rej } = pending.get(msg.id)
      pending.delete(msg.id)
      msg.error ? rej(new Error(JSON.stringify(msg.error))) : res(msg.result)
    }
  }
  // 标记连接失效，后续调用立即报「未启动」，不必等命令超时。
  sock.onclose = () => {
    if (ws === sock) ws = null
    failPending(new Error('CDP 连接已断开'))
  }
  sock.onerror = () => {
    if (ws === sock) ws = null
    failPending(new Error('CDP 连接错误'))
  }
}

function send(method, params = {}, sid = sessionId) {
  const id = ++seq
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      if (!pending.has(id)) return
      pending.delete(id)
      reject(new Error(`CDP 命令超时：${method}`))
    }, SEND_TIMEOUT_MS)
    pending.set(id, {
      res: (v) => { clearTimeout(timer); resolve(v) },
      rej: (e) => { clearTimeout(timer); reject(e) },
    })
    try {
      ws.send(JSON.stringify({ id, method, params, ...(sid ? { sessionId: sid } : {}) }))
    } catch (e) {
      pending.delete(id)
      clearTimeout(timer)
      reject(e)
    }
  })
}

async function evalJs(expr, byValue = true) {
  const r = await send('Runtime.evaluate', { expression: expr, returnByValue: byValue, awaitPromise: true })
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.text || 'JS 执行失败')
  return byValue ? r.result.value : r.result
}

function isPortFree(port, host) {
  return new Promise((resolve) => {
    const srv = net.createServer()
    srv.unref()
    srv.once('error', (err) => resolve(err.code === 'EAFNOSUPPORT' || err.code === 'EADDRNOTAVAIL'))
    srv.once('listening', () => srv.close(() => resolve(true)))
    srv.listen(port, host)
  })
}

async function isPortFreeAll(port) {
  for (const host of PROBE_HOSTS) {
    if (!(await isPortFree(port, host === '[::1]' ? '::1' : host))) return false
  }
  return true
}

// 从 start 起找 count 个 IPv4/IPv6 都空闲的端口；端口被其他会话的 Chromium 占用时不再硬撞。
// 探测与绑定之间仍有竞态，spawnChrome 失败时由调用方换下一个候选端口。
async function pickFreePorts(start, count, maxTries = 200) {
  const ports = []
  for (let port = start; port < start + maxTries && ports.length < count; port++) {
    if (await isPortFreeAll(port)) ports.push(port)
  }
  if (ports.length < count) throw new Error(`找不到 ${count} 个空闲调试端口（${start}-${start + maxTries - 1}）`)
  return ports
}

// Chromium 可能只监听 127.0.0.1，也可能只监听 [::1]，两个都探。
async function probeVersion(port) {
  for (const host of PROBE_HOSTS) {
    try { return await (await fetch(`http://${host}:${port}/json/version`, { signal: AbortSignal.timeout(2000) })).json() } catch {}
  }
  return null
}

async function spawnChrome(port, width, height) {
  // profile 按端口隔离，避免删掉其他会话正在使用的目录，也避免 Chromium 单实例锁转到旧进程后退出。
  const profile = `${PROFILE}-${port}`
  await fsp.rm(profile, { recursive: true, force: true })
  proc = spawn(CHROMIUM, [
    '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
    '--hide-scrollbars', '--force-device-scale-factor=1',
    '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
    '--disable-backgrounding-occluded-windows', '--disable-features=CalculateNativeWinOcclusion',
    `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    `--window-size=${width},${height}`, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'ignore'] })

  let ver = null
  for (let i = 0; i < 50; i++) {
    ver = await probeVersion(port)
    if (ver) break
    if (proc.exitCode !== null) break
    await sleep(300)
  }
  if (!ver) throw new Error(`Chromium 启动失败（端口 ${port}）`)
  return ver
}

async function launch(args = {}) {
  if (proc) await close()
  const width = args.width || 1440
  const height = args.height || 900
  viewport = { width, height }
  // 显式传 port 时只用该端口，且必须空闲，避免连到别人正在跑的 Chromium；否则找两个候选，失败再换下一个。
  let ports
  if (args.port) {
    if (!(await isPortFreeAll(args.port))) throw new Error(`端口 ${args.port} 已被占用`)
    ports = [args.port]
  } else {
    ports = await pickFreePorts(DEBUG_PORT, 2)
  }
  let lastErr = null
  for (const port of ports) {
    try {
      const ver = await spawnChrome(port, width, height)
      await connectWs(ver.webSocketDebuggerUrl)
      // 复用 Chromium 启动自带的空白页，避免多出一个游离标签。
      const { targetInfos } = await send('Target.getTargets', {}, null)
      const page = targetInfos.find((t) => t.type === 'page')
      targetId = page ? page.targetId : (await send('Target.createTarget', { url: 'about:blank' }, null)).targetId
      const attached = await send('Target.attachToTarget', { targetId, flatten: true }, null)
      sessionId = attached.sessionId
      await send('Page.enable')
      await send('Runtime.enable')
      await send('DOM.enable')
      await send('Network.enable')
      await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
      return { ok: true, port, width, height }
    } catch (e) {
      lastErr = e
      await close()
    }
  }
  throw lastErr || new Error('Chromium 启动失败')
}

async function close() {
  failPending(new Error('浏览器已关闭'))
  const child = proc
  try { ws?.close() } catch {}
  try { child?.kill('SIGKILL') } catch {}
  proc = null; ws = null; sessionId = null; targetId = null
  // 等子进程真正退出再返回，否则紧接着用同一端口重启会被误判为已占用。
  if (child && child.exitCode === null && child.signalCode === null) {
    await Promise.race([new Promise((res) => child.once('exit', res)), sleep(3000)])
  }
  return { ok: true }
}

// 列出页面标签；页面新开标签后，用 attach 把后续操作切到目标标签。
async function listTargets() {
  const { targetInfos } = await send('Target.getTargets', {}, null)
  return targetInfos
    .filter((t) => t.type === 'page')
    .map((t) => ({ targetId: t.targetId, url: t.url, title: t.title, current: t.targetId === targetId }))
}

async function attachTarget(id) {
  if (!id) throw new Error('attach 需要 targetId')
  if (id === targetId) return { ok: true, targetId: id, unchanged: true }
  const { targetInfos } = await send('Target.getTargets', {}, null)
  if (!targetInfos.some((t) => t.targetId === id && t.type === 'page')) throw new Error('目标不存在或不是页面：' + id)
  const oldSid = sessionId
  const attached = await send('Target.attachToTarget', { targetId: id, flatten: true }, null)
  sessionId = attached.sessionId
  targetId = id
  await send('Page.enable')
  await send('Runtime.enable')
  await send('DOM.enable')
  await send('Emulation.setDeviceMetricsOverride', { width: viewport.width, height: viewport.height, deviceScaleFactor: 1, mobile: false })
  // 新会话就绪后再释放旧会话，避免中途失败后无可用会话。
  if (oldSid && oldSid !== sessionId) {
    try { await send('Target.detachFromTarget', { sessionId: oldSid }, null) } catch {}
  }
  return { ok: true, targetId: id }
}

async function navigate(url, waitMs = DEFAULT_WAIT_MS, readyText = null, timeoutMs = DEFAULT_NAV_TIMEOUT_MS) {
  // 慢页面可能让 Page.navigate 长时间不返回；超时后停止加载，把状态交给调用方判断。
  let timedOut = false
  const nav = send('Page.navigate', { url }).catch(() => null)
  await Promise.race([nav, sleep(timeoutMs).then(() => { timedOut = true })])
  if (timedOut) {
    try { await send('Page.stopLoading', {}) } catch {}
  }
  await sleep(waitMs)
  // 等待超时不抛错，把结果交给调用方判断。
  const readyTextFound = readyText ? await waitForText(readyText, DEFAULT_TIMEOUT_MS) : null
  return {
    ok: true,
    url,
    path: await evalJs('location.pathname + location.search'),
    title: await evalJs('document.title'),
    readyTextFound,
    timedOut,
  }
}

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

async function saveStorage(file) {
  const target = path.resolve(file)
  const cookies = (await send('Network.getAllCookies')).cookies || []
  const storage = await evalJs(`(() => ({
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

async function loadStorage(file, url = null, timeoutMs = DEFAULT_NAV_TIMEOUT_MS) {
  const target = path.resolve(file)
  const state = JSON.parse(await fsp.readFile(target, 'utf8'))
  const cookies = (state.cookies || []).map(normalizeCookie)
  if (cookies.length) await send('Network.setCookies', { cookies })
  const targetUrl = url || state.url
  if (targetUrl) await navigate(targetUrl, DEFAULT_WAIT_MS, null, timeoutMs)
  const origin = await evalJs('location.origin')
  if (!state.origin || origin !== state.origin) {
    return { ok: false, path: target, url: targetUrl, rebuilt: false, error: `当前页面 origin 与保存时不一致：${origin} != ${state.origin}` }
  }
  await evalJs(`(() => {
    const local = ${JSON.stringify(state.localStorage || {})};
    const session = ${JSON.stringify(state.sessionStorage || {})};
    for (const [k, v] of Object.entries(local)) localStorage.setItem(k, v);
    for (const [k, v] of Object.entries(session)) sessionStorage.setItem(k, v);
  })()`)
  await send('Page.reload', { ignoreCache: false })
  await sleep(DEFAULT_WAIT_MS)
  return {
    ok: true,
    path: target,
    url: targetUrl,
    cookies: cookies.length,
    localStorageKeys: Object.keys(state.localStorage || {}).length,
    sessionStorageKeys: Object.keys(state.sessionStorage || {}).length,
  }
}

async function waitForText(text, timeoutMs = DEFAULT_TIMEOUT_MS) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    const t = await evalJs('document.body ? document.body.innerText : ""')
    if (t && t.includes(text)) return true
    await sleep(500)
  }
  return false
}

async function waitForSelector(selector, timeoutMs = DEFAULT_TIMEOUT_MS) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    if (await evalJs(`!!document.querySelector(${JSON.stringify(selector)})`)) return true
    await sleep(300)
  }
  return false
}

// 页面内共用的空白归一化，多处定位逻辑复用同一份实现。
const PAGE_NORM_EXPR = `const norm = (s) => (s || '').replace(/\\s+/g, '')`

function textClickJs(text, tagHint) {
  return `(() => {
    ${PAGE_NORM_EXPR};
    const target = norm(${JSON.stringify(text)});
    const els = [...document.querySelectorAll(${JSON.stringify(tagHint || 'button,a,li,span,div')})];
    let el = els.find(e => norm(e.innerText) === target);
    if (!el) el = els.find(e => norm(e.innerText).includes(target) && e.offsetParent !== null);
    if (!el) return { code: 'NOT_FOUND', ok: false };
    el.scrollIntoView({block:'center'});
    el.click();
    return { code: 'CLICKED', ok: true };
  })()`
}

// 操作结果统一带 ok / found；页面脚本直接给出 code 与 ok，result 保留原取值。
function status(r, extra = {}) {
  return { result: r.code, ok: r.ok, found: r.ok, ...extra }
}

async function click(args) {
  if (args.selector) {
    const r = await evalJs(`(() => { const el=document.querySelector(${JSON.stringify(args.selector)}); if(!el) return { code: 'NOT_FOUND', ok: false }; el.scrollIntoView({block:'center'}); el.click(); return { code: 'CLICKED', ok: true }; })()`)
    return status(r, { selector: args.selector })
  }
  if (args.text) return status(await evalJs(textClickJs(args.text, args.tags)), { text: args.text })
  if (args.x !== undefined && args.y !== undefined) {
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: args.x, y: args.y, button: 'left', clickCount: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: args.x, y: args.y, button: 'left', clickCount: 1 })
    return status({ code: 'CLICKED', ok: true }, { x: args.x, y: args.y })
  }
  throw new Error('click 需要 selector、text 或 x/y')
}

async function typeText(args) {
  const { selector, text, clear = true, enter = false } = args
  const r = await evalJs(`(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) return { code: 'NOT_FOUND', ok: false };
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    if (${clear}) setter.call(el, '');
    setter.call(el, ${JSON.stringify(text)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return { code: 'TYPED', ok: true };
  })()`)
  if (enter) {
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
  }
  return status(r)
}

async function selectOption(labelText, optionText, selector) {
  const open = await evalJs(`(() => {
    ${PAGE_NORM_EXPR};
    const normLower = (s) => norm(s).toLowerCase();
    let trigger=null;
    if (${JSON.stringify(selector || '')}) trigger=document.querySelector(${JSON.stringify(selector || '')});
    if (!trigger) {
      const labels=[...document.querySelectorAll('label,th,dt,span,div')]
        .filter(e=>e.offsetParent!==null && normLower(e.innerText)===normLower(${JSON.stringify(labelText)}));
      const label=labels[0];
      if (label) {
        const scope=label.closest('label,.form-item,.field,.field-wrap,tr,td,div')||document;
        trigger=scope.querySelector('select,[role=combobox],[aria-haspopup=listbox],[aria-haspopup=true],input:not([type=hidden]),button');
      }
      if (!trigger) trigger=document.querySelector('select,[role=combobox]');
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
  const picked = await evalJs(`(() => {
    ${PAGE_NORM_EXPR};
    const target=norm(${JSON.stringify(optionText)});
    const cands=[...document.querySelectorAll('[role=option],li,option,[data-value],.option,.dropdown-item,.select-option')]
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

async function nextPage() {
  const r = await evalJs(`(() => {
    ${PAGE_NORM_EXPR};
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
  return status(r)
}

async function screenshot(filePath, fullPage = false) {
  const params = { format: 'jpeg', quality: 80, captureBeyondViewport: !!fullPage }
  const cap = await send('Page.captureScreenshot', params)
  await fsp.mkdir(path.dirname(filePath), { recursive: true })
  await fsp.writeFile(filePath, Buffer.from(cap.data, 'base64'))
  return { ok: true, path: filePath, bytes: fs.statSync(filePath).size }
}

// 页面内定位标记目标：矩形直接返回 null，否则按 selector 或可见文字找元素。
const MARK_PICK_EXPR = `(m) => {
    if (m.rect) return null
    if (m.selector) return document.querySelector(m.selector)
    if (!m.text) return null
    const vis = (e) => e.offsetParent !== null || getComputedStyle(e).position === 'fixed'
    const exact = [...document.querySelectorAll('body *')].filter(e => vis(e) && e.children.length === 0 && e.textContent.trim() === m.text)
    if (exact.length) return exact[0]
    const leaf = [...document.querySelectorAll('body *')].filter(e => vis(e) && e.children.length === 0 && e.textContent.includes(m.text))
    if (leaf.length) return leaf[0]
    const any = [...document.querySelectorAll('body *')].filter(e => vis(e) && e.textContent.includes(m.text))
    any.sort((a, b) => a.textContent.length - b.textContent.length)
    return any[0] || null
  }`

async function scrollToFirstMark(marks) {
  await evalJs(`(() => {
    const pick = ${MARK_PICK_EXPR}
    for (const m of ${JSON.stringify(marks)}) {
      const el = pick(m)
      if (el) { el.scrollIntoView({ block: 'center' }); break }
    }
    return 'ok'
  })()`)
}

// 度量标记在文档与视口中的坐标，返回纯数据。
async function measureMarks(marks) {
  return evalJs(`(() => {
    const pick = ${MARK_PICK_EXPR}
    return ${JSON.stringify(marks)}.map((m, i) => {
      let x, y, w, h
      if (m.rect) {
        x = Number(m.rect.x) + window.scrollX
        y = Number(m.rect.y) + window.scrollY
        w = Number(m.rect.w)
        h = Number(m.rect.h)
      } else {
        const el = pick(m)
        if (!el) return { found: false, index: i, label: m.label || m.text || '' }
        const r = el.getBoundingClientRect()
        x = r.x + window.scrollX
        y = r.y + window.scrollY
        w = r.width
        h = r.height
      }
      const vx = x - window.scrollX
      const vy = y - window.scrollY
      return {
        found: true, index: i, dx: x, dy: y, vx, vy, w, h,
        label: m.label || '', color: m.color || '#ff0000',
        pad: m.pad == null ? 4 : Number(m.pad), mask: !!m.mask,
      }
    })
  })()`)
}

const symbols = (n) => (n >= 1 && n <= 20) ? String.fromCharCode(0x245F + n) : `[${n}]`

// 给度量结果补编号、符号和显示文字，并生成图例。
function annotateMarks(raw, numbered) {
  const found = raw.filter((b) => b.found)
  const legend = []
  raw.forEach((b, i) => {
    const no = numbered && b.found ? raw.slice(0, i + 1).filter((x) => x.found).length : 0
    b.no = no
    b.symbol = no ? symbols(no) : ''
    const title = b.label || ''
    if (no) b.display = `${b.symbol} ${title}`.trim()
    else b.display = title
    if (b.found) legend.push(`${b.symbol ? b.symbol + ' ' : ''}${title || `标记 ${i + 1}`}`.trim())
  })
  return { found, legend }
}

// 把度量结果渲染成页面上的标注层，截图后移除。
async function renderMarkLayer(raw, useDocCoords) {
  await evalJs(`(() => {
    document.getElementById('__mcp_mark_layer')?.remove()
    const doc = ${useDocCoords}
    const boxes = ${JSON.stringify(raw)}
    const layer = document.createElement('div')
    layer.id = '__mcp_mark_layer'
    layer.style.cssText = 'position:' + (doc ? 'absolute' : 'fixed') + ';left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none'
    for (const b of boxes) {
      if (!b.found) continue
      const x = doc ? b.dx : b.vx
      const y = doc ? b.dy : b.vy
      const box = document.createElement('div')
      const fill = b.mask ? 'background:rgba(0,0,0,.9);backdrop-filter:blur(6px);' : ''
      box.style.cssText = 'position:absolute;box-sizing:border-box;' + fill +
        'border:4px solid ' + b.color + ';' +
        'left:' + (x - b.pad) + 'px;top:' + (y - b.pad) + 'px;' +
        'width:' + (b.w + b.pad * 2) + 'px;height:' + (b.h + b.pad * 2) + 'px'
      layer.appendChild(box)
      if (b.display) {
        const tag = document.createElement('div')
        tag.textContent = b.display
        const below = y < 34
        tag.style.cssText = 'position:absolute;width:max-content;max-width:520px;white-space:normal;background:#fff;color:' + b.color + ';' +
          'border:2px solid ' + b.color + ';padding:2px 6px;border-radius:3px;' +
          'font:16px/22px "Noto Sans CJK SC","Microsoft YaHei",sans-serif;' +
          'left:' + (x - b.pad) + 'px;top:' + (below ? y + b.h + b.pad + 6 : (y - 34)) + 'px'
        layer.appendChild(tag)
      }
    }
    document.documentElement.appendChild(layer)
    return 'ok'
  })()`)
}

// 计算只截标记区域的裁剪框（文档坐标）。
function planCrop(found, margin) {
  const labelRoom = 42
  const xs = found.map((b) => b.dx - b.pad - margin)
  const ys = found.map((b) => b.dy - b.pad - margin - labelRoom)
  const xe = found.map((b) => b.dx + b.w + b.pad + margin)
  const ye = found.map((b) => b.dy + b.h + b.pad + margin)
  const x = Math.max(0, Math.min(...xs))
  const y = Math.max(0, Math.min(...ys))
  return { x, y, width: Math.max(...xe) - x, height: Math.max(...ye) - y, scale: 1 }
}

// 截图并给目标位置加框、编号和文字；支持元素、文字、矩形区域、打码与裁剪。
async function screenshotMarked(args = {}) {
  const filePath = args.path
  const marks = Array.isArray(args.marks) ? args.marks : []
  const fullPage = !!args.fullPage
  const crop = args.crop === 'marks'
  const margin = args.margin == null ? 24 : Number(args.margin)
  const numbered = args.numbered !== false
  if (!filePath) throw new Error('path 不能为空')
  if (!marks.length) throw new Error('marks 不能为空')

  if (!fullPage && !crop) {
    await scrollToFirstMark(marks)
    await sleep(300)
  }

  const raw = await measureMarks(marks)
  const { found, legend } = annotateMarks(raw, numbered)
  const useDocCoords = fullPage || crop

  await renderMarkLayer(raw, useDocCoords)

  const params = {
    format: args.format || 'png',
    captureBeyondViewport: useDocCoords,
  }
  if (params.format === 'jpeg') params.quality = args.quality ?? 80
  if (crop) {
    if (!found.length) throw new Error('没有可用标记，无法按 marks 裁剪')
    params.clip = planCrop(found, margin)
  }

  try {
    const cap = await send('Page.captureScreenshot', params)
    await fsp.mkdir(path.dirname(filePath), { recursive: true })
    await fsp.writeFile(filePath, Buffer.from(cap.data, 'base64'))
  } finally {
    await evalJs(`document.getElementById('__mcp_mark_layer')?.remove()`)
  }
  return { ok: true, path: filePath, bytes: fs.statSync(filePath).size, crop: params.clip || null, legend, marks: raw }
}

async function uploadFile(selector, filePath) {
  const obj = await evalJs(`document.querySelector(${JSON.stringify(selector)})`, false)
  if (!obj || !obj.objectId) throw new Error('文件输入框未找到：' + selector)
  await send('DOM.setFileInputFiles', { files: [filePath], objectId: obj.objectId })
  return { ok: true, selector, filePath }
}

// 工具注册表：schema 与执行逻辑同处一条，tools/list 与调用分发都从这里派生。
const registry = [
  {
    name: 'browser_launch',
    description: '启动无头 Chromium（进程内复用一个实例）',
    inputSchema: { type: 'object', properties: { width: { type: 'number' }, height: { type: 'number' }, port: { type: 'number' } } },
    run: (args) => launch(args),
  },
  {
    name: 'browser_navigate',
    description: '打开 URL，可等待指定文本出现；慢页面超时后停止加载并返回 timedOut',
    inputSchema: {
      type: 'object',
      properties: {
        url: { type: 'string' },
        waitMs: { type: 'number', description: '导航后固定等待毫秒，默认 2000' },
        readyText: { type: 'string' },
        timeoutMs: { type: 'number', description: '导航超时毫秒，超时后停止加载，默认 30000' },
      },
      required: ['url'],
    },
    run: (args) => navigate(args.url, args.waitMs ?? DEFAULT_WAIT_MS, args.readyText, args.timeoutMs ?? DEFAULT_NAV_TIMEOUT_MS),
  },
  {
    name: 'browser_click',
    description: '点击元素：按 selector、按可见文字或按坐标',
    inputSchema: { type: 'object', properties: { selector: { type: 'string' }, text: { type: 'string' }, tags: { type: 'string' }, x: { type: 'number' }, y: { type: 'number' } } },
    run: (args) => click(args),
  },
  {
    name: 'browser_type',
    description: '向输入框写入文本（触发 input/change）',
    inputSchema: { type: 'object', properties: { selector: { type: 'string' }, text: { type: 'string' }, clear: { type: 'boolean' }, enter: { type: 'boolean' } }, required: ['selector', 'text'] },
    run: (args) => typeText(args),
  },
  {
    name: 'browser_select',
    description: '选择下拉选项：支持原生 select 与自定义下拉，按字段标签与选项文字定位',
    inputSchema: { type: 'object', properties: { labelText: { type: 'string' }, optionText: { type: 'string' }, selector: { type: 'string' } }, required: ['labelText', 'optionText'] },
    run: (args) => selectOption(args.labelText, args.optionText, args.selector),
  },
  {
    name: 'browser_next_page',
    description: '点击分页“下一页”：按 aria-label、title、文字与常见分页类名查找',
    inputSchema: { type: 'object', properties: {} },
    run: () => nextPage(),
  },
  {
    name: 'browser_wait_for',
    description: '等待文本或选择器出现',
    inputSchema: { type: 'object', properties: { text: { type: 'string' }, selector: { type: 'string' }, timeoutMs: { type: 'number' } } },
    run: async (args) => {
      let found
      if (args.selector) found = await waitForSelector(args.selector, args.timeoutMs ?? DEFAULT_TIMEOUT_MS)
      else if (args.text) found = await waitForText(args.text, args.timeoutMs ?? DEFAULT_TIMEOUT_MS)
      else throw new Error('需要 text 或 selector')
      return { found, ok: found }
    },
  },
  {
    name: 'browser_text',
    description: '读取页面或指定元素的 innerText',
    inputSchema: { type: 'object', properties: { selector: { type: 'string' } } },
    run: (args) => {
      if (args.selector) return evalJs(`(() => { const el=document.querySelector(${JSON.stringify(args.selector)}); return el?el.innerText:null })()`)
      return evalJs('document.body ? document.body.innerText : ""')
    },
  },
  {
    name: 'browser_eval',
    description: '在页面执行 JS 并返回结果；结果过大时截断，返回 preview',
    inputSchema: {
      type: 'object',
      properties: {
        expression: { type: 'string' },
        maxChars: { type: 'number', description: '返回文本最大字符数，默认 20000，0 表示不截断' },
      },
      required: ['expression'],
    },
    run: async (args) => clampEvalResult(await evalJs(args.expression), args.maxChars ?? DEFAULT_EVAL_MAX_CHARS),
  },
  {
    name: 'browser_screenshot',
    description: '截图保存到本地路径；需要红框/文字标注时优先用 browser_screenshot_marked',
    inputSchema: { type: 'object', properties: { path: { type: 'string' }, fullPage: { type: 'boolean' } }, required: ['path'] },
    run: (args) => screenshot(args.path, args.fullPage),
  },
  {
    name: 'browser_screenshot_marked',
    description: '截图并在目标位置画红框、写文字标注；marks 支持 selector 或按可见文字定位',
    inputSchema: {
      type: 'object',
      properties: {
        path: { type: 'string' },
        fullPage: { type: 'boolean' },
        format: { type: 'string', enum: ['png', 'jpeg'], description: '默认 png' },
        quality: { type: 'number' },
        numbered: { type: 'boolean', description: '自动加 ①②③ 编号，默认 true' },
        crop: { type: 'string', enum: ['marks'], description: '只截标记区域' },
        margin: { type: 'number', description: 'crop 时四周留白，默认 24' },
        marks: {
          type: 'array',
          items: {
            type: 'object',
            properties: {
              selector: { type: 'string' },
              text: { type: 'string', description: '按可见文字定位元素' },
              rect: {
                type: 'object',
                description: '文档坐标矩形，元素不好定位时使用',
                properties: { x: { type: 'number' }, y: { type: 'number' }, w: { type: 'number' }, h: { type: 'number' } },
                required: ['x', 'y', 'w', 'h'],
              },
              label: { type: 'string', description: '画在框旁的标注文字' },
              color: { type: 'string', description: '默认 #ff0000' },
              pad: { type: 'number', description: '框外扩像素，默认 4' },
              mask: { type: 'boolean', description: '遮罩打码（黑底+模糊）' },
            },
          },
        },
      },
      required: ['path', 'marks'],
    },
    run: (args) => screenshotMarked(args),
  },
  {
    name: 'browser_scroll',
    description: '滚动：坐标或元素滚入视野',
    inputSchema: { type: 'object', properties: { x: { type: 'number' }, y: { type: 'number' }, selector: { type: 'string' } } },
    run: async (args) => {
      if (args.selector) {
        const r = await evalJs(`(() => { const el=document.querySelector(${JSON.stringify(args.selector)}); if(!el) return { code: 'NOT_FOUND', ok: false }; el.scrollIntoView({block:'center'}); return { code: 'SCROLLED', ok: true }; })()`)
        return status(r, { selector: args.selector })
      }
      await evalJs(`window.scrollBy(${args.x || 0}, ${args.y || 0})`)
      return { ok: true }
    },
  },
  {
    name: 'browser_upload',
    description: '给 input[type=file] 设置本地文件',
    inputSchema: { type: 'object', properties: { selector: { type: 'string' }, filePath: { type: 'string' } }, required: ['selector', 'filePath'] },
    run: (args) => uploadFile(args.selector, args.filePath),
  },
  {
    name: 'browser_set_storage',
    description: '写入 sessionStorage/localStorage（用于登录态注入）',
    inputSchema: { type: 'object', properties: { type: { type: 'string', enum: ['session', 'local'] }, key: { type: 'string' }, value: { type: 'string' } }, required: ['type', 'key', 'value'] },
    run: async (args) => {
      const store = args.type === 'local' ? 'localStorage' : 'sessionStorage'
      await evalJs(`${store}.setItem(${JSON.stringify(args.key)}, ${JSON.stringify(args.value)})`)
      return { ok: true, type: args.type, key: args.key }
    },
  },
  {
    name: 'browser_save_storage',
    description: '把当前页面的 Cookie、localStorage、sessionStorage 保存为 JSON，供下次启动恢复登录态',
    inputSchema: { type: 'object', properties: { path: { type: 'string', description: '保存文件路径' } }, required: ['path'] },
    run: (args) => saveStorage(args.path),
  },
  {
    name: 'browser_load_storage',
    description: '读取 browser_save_storage 的文件，恢复 Cookie 后打开原 URL，并写回 localStorage/sessionStorage',
    inputSchema: {
      type: 'object',
      properties: {
        path: { type: 'string', description: '保存文件路径' },
        url: { type: 'string', description: '覆盖保存时的 URL' },
        timeoutMs: { type: 'number', description: '导航超时毫秒，默认 30000' },
      },
      required: ['path'],
    },
    run: (args) => loadStorage(args.path, args.url ?? null, args.timeoutMs ?? DEFAULT_NAV_TIMEOUT_MS),
  },
  {
    name: 'browser_target',
    description: '列出页面标签或切换到指定标签（页面新开标签后使用）',
    inputSchema: { type: 'object', properties: { action: { type: 'string', enum: ['list', 'attach'] }, targetId: { type: 'string' } }, required: ['action'] },
    run: (args) => {
      if (args.action === 'list') return listTargets()
      if (args.action === 'attach') return attachTarget(args.targetId)
      throw new Error('action 需要 list 或 attach')
    },
  },
  {
    name: 'browser_close',
    description: '关闭浏览器',
    inputSchema: { type: 'object', properties: {} },
    run: () => close(),
  },
]

const tools = registry.map(({ name, description, inputSchema }) => ({ name, description, inputSchema }))
const toolByName = new Map(registry.map((t) => [t.name, t]))

async function runTool(name, args = {}) {
  const tool = toolByName.get(name)
  if (!tool) throw new Error('未知工具：' + name)
  if (name !== 'browser_launch' && !ws) throw new Error('浏览器未启动，先调用 browser_launch')
  return tool.run(args)
}

function sendMsg(obj) { process.stdout.write(JSON.stringify(obj) + '\n') }

async function handleMessage(msg) {
  try {
    if (msg.method === 'initialize') {
      sendMsg({ jsonrpc: '2.0', id: msg.id, result: { protocolVersion: '2024-11-05', capabilities: { tools: {} }, serverInfo: { name: 'chromium', version: PLUGIN_VERSION } } })
    } else if (msg.method === 'tools/list') {
      sendMsg({ jsonrpc: '2.0', id: msg.id, result: { tools } })
    } else if (msg.method === 'tools/call') {
      const { name, arguments: args = {} } = msg.params || {}
      const result = await runTool(name, args)
      sendMsg({ jsonrpc: '2.0', id: msg.id, result: { content: [{ type: 'text', text: typeof result === 'string' ? result : JSON.stringify(result, null, 2) }] } })
    } else if (msg.method === 'ping') {
      sendMsg({ jsonrpc: '2.0', id: msg.id, result: {} })
    } else {
      sendMsg({ jsonrpc: '2.0', id: msg.id, error: { code: -32601, message: 'Method not found: ' + msg.method } })
    }
  } catch (e) {
    sendMsg({ jsonrpc: '2.0', id: msg.id, error: { code: -32000, message: e.message } })
  }
}

// 逐条串行执行：同一浏览器会话上的工具调用不能交错。
function startServer() {
  let buffer = ''
  let queue = Promise.resolve()
  process.stdin.setEncoding('utf8')
  process.stdin.on('data', (chunk) => {
    buffer += chunk
    let idx
    while ((idx = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, idx).trim()
      buffer = buffer.slice(idx + 1)
      if (!line) continue
      let msg
      try { msg = JSON.parse(line) } catch { continue }
      if (msg.id === undefined) continue
      queue = queue.then(() => handleMessage(msg))
    }
  })
  process.stdin.resume()
  process.on('SIGTERM', async () => { await close(); process.exit(0) })
}

// 作为入口运行时才接管 stdio；被测试导入时不启动服务。
const entryPath = process.argv[1] ? path.resolve(process.argv[1]) : ''
if (entryPath === fileURLToPath(import.meta.url)) startServer()

export { annotateMarks, isPortFreeAll, planCrop, registry, status, symbols }
