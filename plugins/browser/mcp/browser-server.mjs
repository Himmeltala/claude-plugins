#!/usr/bin/env node
/*
 * @Author: zhengrenfu
 * @Date: 2026-11-27 15:48:35
 * @LastEditors: zhengrenfu
 * @LastEditTime: 2026-11-27 15:48:35
 * @FilePath: \plugins\testing\mcp\browser-server.mjs
 * @Description: 无头浏览器 MCP 服务，提供多实例、导航、点击、输入、下拉、翻页、截图、上传、存储、iframe、下载、弹窗与控制台采集工具。
 */
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import fsp from 'node:fs/promises'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'

const CHROMIUM = process.env.CHROMIUM_BIN || '/usr/bin/chromium'
const TESSERACT = process.env.TESSERACT_BIN || '/usr/bin/tesseract'
const OCR_TIMEOUT_MS = 60000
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

// 未指定实例时只有唯一实例才自动选中，多个实例必须由调用方明确指定。
function resolveInstanceId(ids, requested) {
  if (requested) {
    if (!ids.includes(requested)) throw new Error(`实例不存在：${requested}（现有：${ids.join(', ') || '无'}）`)
    return requested
  }
  if (ids.length === 1) return ids[0]
  if (ids.length === 0) throw new Error('浏览器未启动，先调用 browser_launch')
  throw new Error(`存在多个实例，请传 instanceId（现有：${ids.join(', ')}）`)
}

let proc = null
let ws = null
let debugPort = null
let processStarting = null
let instanceSeq = 0
let generation = 0
let seq = 0
const instances = new Map()
const pending = new Map()
const sessionOwner = new Map()
const frameOwner = new Map()
const downloadOwner = new Map()
let debugProfile = null

// 通道断开时回收全部未结算命令，避免调用方永久挂起。
function failPending(err) {
  for (const { rej } of pending.values()) rej(err)
  pending.clear()
}

// 关闭实例时只拒绝该实例的在途命令，其他实例不受影响。
function failPendingByInstance(instId, err) {
  for (const [id, entry] of pending) {
    if (entry.instId !== instId) continue
    pending.delete(id)
    entry.rej(err)
  }
}

// 浏览器断开或进程退出后，所有实例失效并清空；代数递增用于拦截启动期间的旧实例。
function resetBrowser(err) {
  for (const inst of instances.values()) inst.closed = true
  instances.clear()
  sessionOwner.clear()
  frameOwner.clear()
  downloadOwner.clear()
  failPending(err)
  proc = null
  ws = null
  debugPort = null
  generation++
}

// 登记实例当前文档内的全部 frame，用于下载归属与 frame 操作。
function registerFrameTree(inst, frameTree) {
  if (inst.frameIds) {
    for (const id of inst.frameIds) if (frameOwner.get(id) === inst.id) frameOwner.delete(id)
  }
  const ids = new Set()
  const walk = (node) => {
    ids.add(node.frame.id)
    frameOwner.set(node.frame.id, inst.id)
    for (const child of node.childFrames || []) walk(child)
  }
  walk(frameTree)
  inst.frameIds = ids
  inst.mainFrameId = frameTree.frame.id
}

// 跨站 iframe 不在 frame tree 里，单独登记 targetId，供下载与 frame 操作归属。
async function registerOopifTargets(inst) {
  try {
    const { targetInfos } = await send('Target.getTargets', {}, null, inst.id)
    const ids = new Set()
    for (const t of targetInfos) {
      if (t.type === 'iframe' && t.browserContextId === inst.contextId) {
        ids.add(t.targetId)
        frameOwner.set(t.targetId, inst.id)
      }
    }
    if (inst.oopifIds) {
      for (const id of inst.oopifIds) if (!ids.has(id) && frameOwner.get(id) === inst.id) frameOwner.delete(id)
    }
    inst.oopifIds = ids
  } catch {}
}

async function refreshFrameTree(inst) {
  try {
    registerFrameTree(inst, (await cdp(inst, 'Page.getFrameTree')).frameTree)
    await registerOopifTargets(inst)
  } catch {}
}

async function detachFrameSession(inst, sessionId) {
  try { await send('Target.detachFromTarget', { sessionId }, null, inst.id) } catch {}
  sessionOwner.delete(sessionId)
  inst.frameSessions.delete(sessionId)
}

// 离开 iframe 前先释放跨站会话，否则旧会话继续收事件，控制台会重复。
async function leaveFrame(inst) {
  const frame = inst.activeFrame
  if (frame?.kind === 'oopif') await detachFrameSession(inst, frame.sessionId)
  inst.activeFrame = null
}

function pushConsole(inst, level, type, text) {
  inst.console.push({ time: new Date().toISOString(), level, type, text: String(text) })
  if (inst.console.length > 200) inst.console.shift()
}

// CDP 事件按会话找到实例；控制台、异常、日志、资源失败进环形缓冲。
function handleEvent(msg) {
  const inst = msg.sessionId ? sessionOwner.get(msg.sessionId) : null
  const p = msg.params || {}
  if (msg.method === 'Browser.downloadWillBegin') {
    let owner = frameOwner.get(p.frameId) ? instances.get(frameOwner.get(p.frameId)) : null
    if (!owner && instances.size === 1) owner = [...instances.values()][0]
    if (!owner) return
    owner.downloads.push({ guid: p.guid, url: p.url, filename: p.suggestedFilename, state: 'started', path: null, bytes: 0 })
    downloadOwner.set(p.guid, owner)
    return
  }
  if (msg.method === 'Browser.downloadProgress') {
    const owner = downloadOwner.get(p.guid)
    if (!owner) return
    const entry = owner.downloads.find((d) => d.guid === p.guid)
    if (!entry) return
    entry.state = p.state
    if (typeof p.receivedBytes === 'number') entry.bytes = p.receivedBytes
    if (p.filePath) entry.path = p.filePath
    if (p.state === 'completed' || p.state === 'canceled') downloadOwner.delete(p.guid)
    return
  }
  if (msg.method === 'Runtime.executionContextCreated') {
    if (!inst) return
    const c = p.context || {}
    const frameId = c.auxData?.frameId
    if (frameId && c.auxData?.isDefault) inst.contexts.set(frameId, c.id)
    return
  }
  if (msg.method === 'Runtime.executionContextDestroyed') {
    if (!inst) return
    for (const [frameId, id] of inst.contexts) if (id === p.executionContextId) inst.contexts.delete(frameId)
    if (inst.activeFrame?.kind === 'same' && inst.activeFrame.contextId === p.executionContextId) inst.activeFrame = null
    return
  }
  if (msg.method === 'Page.frameNavigated') {
    if (!inst || p.frame?.parentId) return
    inst.activeFrame = null
    refreshFrameTree(inst)
    return
  }
  if (msg.method === 'Target.detachedFromTarget') {
    // 根会话收到的 detach 事件没有 msg.sessionId，需要按 frameSessions 反查归属。
    const sid = p.sessionId
    const owner = inst || sessionOwner.get(sid) || [...instances.values()].find((i) => i.frameSessions.has(sid))
    if (owner) {
      if (owner.activeFrame?.kind === 'oopif' && owner.activeFrame.sessionId === sid) owner.activeFrame = null
      owner.frameSessions.delete(sid)
    }
    sessionOwner.delete(sid)
    return
  }
  if (msg.method === 'Runtime.consoleAPICalled') {
    if (!inst) return
    const level = p.type === 'warning' ? 'warning' : (p.type === 'error' || p.type === 'assert' ? 'error' : (p.type === 'info' || p.type === 'debug' ? 'info' : 'log'))
    const text = (p.args || []).map((a) => a.value ?? a.description ?? a.type ?? '').join(' ')
    pushConsole(inst, level, p.type, text)
  } else if (msg.method === 'Runtime.exceptionThrown') {
    if (!inst) return
    const d = p.exceptionDetails || {}
    pushConsole(inst, 'error', 'exception', d.exception?.description || d.text || '页面异常')
  } else if (msg.method === 'Log.entryAdded') {
    if (!inst) return
    const e = p.entry || {}
    const level = e.level === 'error' ? 'error' : (e.level === 'warning' ? 'warning' : 'log')
    pushConsole(inst, level, e.source || 'log', e.text || '')
  } else if (msg.method === 'Network.loadingFailed') {
    if (!inst) return
    pushConsole(inst, 'error', 'network', `${p.type || '资源'} 加载失败：${p.errorText || ''}`)
  } else if (msg.method === 'Network.responseReceived') {
    if (!inst) return
    const res = p.response || {}
    inst.responses.push({
      time: new Date().toISOString(),
      url: res.url,
      status: res.status,
      mimeType: res.mimeType,
      type: p.type,
      requestId: p.requestId,
    })
    if (inst.responses.length > 100) inst.responses.shift()
    if (res.status >= 400) pushConsole(inst, 'error', 'http', `${res.status} ${res.url}`)
  } else if (msg.method === 'Page.javascriptDialogOpening') {
    // 弹窗不自动处理会卡住整个页面，收到就按策略回应。
    const policy = inst?.dialogPolicy || { accept: true, promptText: null }
    if (inst) {
      inst.dialogs.push({ time: new Date().toISOString(), type: p.type, message: p.message, accepted: policy.accept })
      if (inst.dialogs.length > 100) inst.dialogs.shift()
    }
    const params = { accept: policy.accept }
    if (policy.accept && p.type === 'prompt' && policy.promptText != null) params.promptText = policy.promptText
    send('Page.handleJavaScriptDialog', params, msg.sessionId).catch(() => {})
  }
}

function handleDisconnect(err) {
  const child = proc
  proc = null
  ws = null
  debugPort = null
  try { child?.kill('SIGKILL') } catch {}
  resetBrowser(err)
}

async function connectWs(url) {
  const sock = new WebSocket(url)
  ws = sock
  await new Promise((res, rej) => { sock.onopen = res; sock.onerror = rej })
  sock.onmessage = (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id) {
      if (!pending.has(msg.id)) return
      const { res, rej } = pending.get(msg.id)
      pending.delete(msg.id)
      msg.error ? rej(new Error(JSON.stringify(msg.error))) : res(msg.result)
      return
    }
    handleEvent(msg)
  }
  // 标记连接失效，后续调用立即报「未启动」，不必等命令超时；实例一并作废。
  sock.onclose = () => {
    if (ws !== sock) return
    handleDisconnect(new Error('CDP 连接已断开，先调用 browser_launch'))
  }
  sock.onerror = () => {
    if (ws !== sock) return
    handleDisconnect(new Error('CDP 连接错误，先调用 browser_launch'))
  }
}

function send(method, params = {}, sid = null, instId = null) {
  const id = ++seq
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      if (!pending.has(id)) return
      pending.delete(id)
      reject(new Error(`CDP 命令超时：${method}`))
    }, SEND_TIMEOUT_MS)
    pending.set(id, {
      instId,
      res: (v) => { clearTimeout(timer); resolve(v) },
      rej: (e) => { clearTimeout(timer); reject(e) },
    })
    try {
      if (!ws) throw new Error('浏览器未启动，先调用 browser_launch')
      ws.send(JSON.stringify({ id, method, params, ...(sid ? { sessionId: sid } : {}) }))
    } catch (e) {
      pending.delete(id)
      clearTimeout(timer)
      reject(e)
    }
  })
}

// 实例上的 CDP 命令统一走实例的会话，避免串到别的页面。
function cdp(inst, method, params = {}) {
  if (inst.closed) return Promise.reject(new Error('实例已关闭'))
  return send(method, params, inst.sessionId, inst.id)
}

// 等待类操作在 sleep 之后检查实例是否已被关闭，避免关闭后仍返回成功。
function ensureOpen(inst) {
  if (inst.closed) throw new Error('实例已关闭')
}

// 活动 frame 内执行：同源带 executionContextId，跨域用独立会话。
async function evalJs(inst, expr, byValue = true) {
  const params = { expression: expr, returnByValue: byValue, awaitPromise: true }
  const frame = inst.activeFrame
  let r
  if (frame?.kind === 'same') r = await send('Runtime.evaluate', { ...params, contextId: frame.contextId }, inst.sessionId, inst.id)
  else if (frame?.kind === 'oopif') r = await send('Runtime.evaluate', params, frame.sessionId, inst.id)
  else r = await cdp(inst, 'Runtime.evaluate', params)
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.text || 'JS 执行失败')
  return byValue ? r.result.value : r.result
}

// 存储工具只作用于主页面，避免进入 iframe 后写错 origin。
async function evalMain(inst, expr, byValue = true) {
  const r = await cdp(inst, 'Runtime.evaluate', { expression: expr, returnByValue: byValue, awaitPromise: true })
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.text || 'JS 执行失败')
  return byValue ? r.result.value : r.result
}

function frameSend(inst, method, params = {}) {
  const frame = inst.activeFrame
  if (frame?.kind === 'oopif') return send(method, params, frame.sessionId, inst.id)
  return cdp(inst, method, params)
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

function assertChromium() {
  try {
    fs.accessSync(CHROMIUM, fs.constants.X_OK)
  } catch {
    throw new Error(`Chromium 不存在：${CHROMIUM}，请安装 chromium 或设置环境变量 CHROMIUM_BIN 指向浏览器可执行文件`)
  }
}

async function spawnChrome(port, width, height) {
  // profile 按端口隔离，避免删掉其他会话正在使用的目录，也避免 Chromium 单实例锁转到旧进程后退出。
  const profile = `${PROFILE}-${port}`
  debugProfile = profile
  await fsp.rm(profile, { recursive: true, force: true })
  proc = spawn(CHROMIUM, [
    '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
    '--hide-scrollbars', '--force-device-scale-factor=1',
    '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
    '--disable-backgrounding-occluded-windows', '--disable-features=CalculateNativeWinOcclusion',
    `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    `--window-size=${width},${height}`, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'ignore'] })
  const child = proc
  // 进程自己退出（崩溃、被外部杀掉）时，实例全部作废，下一次 launch 能重新起进程。
  child.once('exit', () => {
    if (proc !== child) return
    handleDisconnect(new Error('浏览器进程已退出，先调用 browser_launch'))
  })
  child.once('error', () => {
    if (proc !== child) return
    handleDisconnect(new Error('浏览器进程启动失败，先调用 browser_launch'))
  })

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

function processAlive() {
  return !!proc && !!ws && debugPort !== null && proc.exitCode === null && proc.signalCode === null
}

// 进程级互斥：两个代理同时首次 launch 也只起一个 Chromium。
async function ensureProcess(args = {}) {
  if (processStarting) return processStarting
  if (processAlive()) return { port: debugPort }
  if (proc) await closeProcess()
  if (processStarting) return processStarting
  processStarting = startProcess(args).finally(() => { processStarting = null })
  return processStarting
}

async function startProcess(args = {}) {
  assertChromium()
  const width = args.width || 1440
  const height = args.height || 900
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
      debugPort = port
      return { port }
    } catch (e) {
      lastErr = e
      await closeProcess()
    }
  }
  throw lastErr || new Error('Chromium 启动失败')
}

async function createBrowserContext() {
  return (await send('Target.createBrowserContext', {})).browserContextId
}

async function disposeBrowserContext(browserContextId) {
  await send('Target.disposeBrowserContext', { browserContextId })
}

// 每个实例一个隔离浏览器上下文，cookie 与本地存储互不可见。
async function launchInstance(args = {}) {
  const { port } = await ensureProcess(args)
  const gen = generation
  const width = args.width || 1440
  const height = args.height || 900
  let browserContextId = null
  try {
    browserContextId = await createBrowserContext()
    const { targetId } = await send('Target.createTarget', { url: 'about:blank', browserContextId })
    const { sessionId: sid } = await send('Target.attachToTarget', { targetId, flatten: true })
    const inst = {
      id: `b${++instanceSeq}`,
      contextId: browserContextId,
      targetId,
      sessionId: sid,
      viewport: { width, height },
      queue: Promise.resolve(),
      console: [],
      dialogPolicy: { accept: true, promptText: null },
      dialogs: [],
      downloads: [],
      responses: [],
      contexts: new Map(),
      frameSessions: new Map(),
      activeFrame: null,
    }
    await cdp(inst, 'Page.enable')
    await cdp(inst, 'Runtime.enable')
    await cdp(inst, 'DOM.enable')
    await cdp(inst, 'Network.enable')
    await cdp(inst, 'Log.enable')
    await cdp(inst, 'Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
    registerFrameTree(inst, (await cdp(inst, 'Page.getFrameTree')).frameTree)
    await registerOopifTargets(inst)
    const downloadDir = path.join(debugProfile, 'downloads', browserContextId)
    await fsp.mkdir(downloadDir, { recursive: true })
    await send('Browser.setDownloadBehavior', {
      behavior: 'allow',
      downloadPath: downloadDir,
      eventsEnabled: true,
      browserContextId,
    })
    // 启动期间浏览器被关闭或重启时，不再登记这个已失效的实例。
    if (gen !== generation) throw new Error('浏览器已重启，请重新调用 browser_launch')
    instances.set(inst.id, inst)
    sessionOwner.set(inst.sessionId, inst)
    let storage = null
    if (args.storage) {
      try { storage = await loadStorage(inst, args.storage) } catch (e) { storage = { ok: false, error: e.message } }
    }
    return { ok: true, instanceId: inst.id, port, width, height, ...(storage ? { storage } : {}) }
  } catch (e) {
    if (browserContextId) {
      try { await disposeBrowserContext(browserContextId) } catch {}
    }
    if (instances.size === 0 && proc) await closeProcess()
    throw e
  }
}

async function closeProcess() {
  failPending(new Error('浏览器已关闭'))
  sessionOwner.clear()
  frameOwner.clear()
  downloadOwner.clear()
  const child = proc
  try { ws?.close() } catch {}
  try { child?.kill('SIGKILL') } catch {}
  proc = null; ws = null; debugPort = null
  generation++
  // 等子进程真正退出再返回，否则紧接着用同一端口重启会被误判为已占用。
  if (child && child.exitCode === null && child.signalCode === null) {
    await Promise.race([new Promise((res) => child.once('exit', res)), sleep(3000)])
  }
}

async function closeInstance(inst) {
  inst.closed = true
  instances.delete(inst.id)
  for (const sid of [...inst.frameSessions.keys()]) await detachFrameSession(inst, sid)
  for (const [sid, owner] of sessionOwner) if (owner === inst) sessionOwner.delete(sid)
  if (inst.frameIds) for (const id of inst.frameIds) if (frameOwner.get(id) === inst.id) frameOwner.delete(id)
  if (inst.oopifIds) for (const id of inst.oopifIds) if (frameOwner.get(id) === inst.id) frameOwner.delete(id)
  for (const [guid, owner] of downloadOwner) if (owner === inst) downloadOwner.delete(guid)
  failPendingByInstance(inst.id, new Error('实例已关闭'))
  try { await disposeBrowserContext(inst.contextId) } catch {}
  if (instances.size === 0) await closeProcess()
  return { ok: true, instanceId: inst.id }
}

async function closeTool(args = {}) {
  const ids = [...instances.keys()]
  if (args.saveStorage) {
    if (args.all) throw new Error('saveStorage 需要指定单个实例')
    const id = resolveInstanceId(ids, args.instanceId)
    const inst = instances.get(id)
    const saved = await saveStorage(inst, args.saveStorage)
    await closeInstance(inst)
    return { ok: true, closed: [id], saved: saved.path }
  }
  if (args.all) {
    for (const id of ids) {
      const inst = instances.get(id)
      if (inst) await closeInstance(inst)
    }
    return { ok: true, closed: ids }
  }
  if (!args.instanceId && ids.length === 0) return { ok: true, closed: [] }
  const id = resolveInstanceId(ids, args.instanceId)
  await closeInstance(instances.get(id))
  return { ok: true, closed: [id] }
}

// 列出页面标签；页面新开标签后，用 attach 把后续操作切到目标标签。
async function listTargets(inst) {
  const { targetInfos } = await send('Target.getTargets', {}, null, inst.id)
  return targetInfos
    .filter((t) => t.type === 'page' && t.browserContextId === inst.contextId)
    .map((t) => ({ targetId: t.targetId, url: t.url, title: t.title, current: t.targetId === inst.targetId }))
}

async function attachTarget(inst, id) {
  if (!id) throw new Error('attach 需要 targetId')
  if (id === inst.targetId) return { ok: true, targetId: id, unchanged: true }
  const { targetInfos } = await send('Target.getTargets', {}, null, inst.id)
  if (!targetInfos.some((t) => t.targetId === id && t.type === 'page' && t.browserContextId === inst.contextId)) {
    throw new Error('目标不存在或不是本实例的页面：' + id)
  }
  const oldSid = inst.sessionId
  inst.activeFrame = null
  for (const sid of [...inst.frameSessions.keys()]) await detachFrameSession(inst, sid)
  inst.contexts.clear()
  sessionOwner.delete(oldSid)
  const attached = await send('Target.attachToTarget', { targetId: id, flatten: true }, null, inst.id)
  inst.sessionId = attached.sessionId
  inst.targetId = id
  sessionOwner.set(inst.sessionId, inst)
  await cdp(inst, 'Page.enable')
  await cdp(inst, 'Runtime.enable')
  await cdp(inst, 'DOM.enable')
  await cdp(inst, 'Network.enable')
  await cdp(inst, 'Log.enable')
  await cdp(inst, 'Emulation.setDeviceMetricsOverride', { width: inst.viewport.width, height: inst.viewport.height, deviceScaleFactor: 1, mobile: false })
  await refreshFrameTree(inst)
  // 新会话就绪后再释放旧会话，避免中途失败后无可用会话。
  if (oldSid && oldSid !== inst.sessionId) {
    try { await send('Target.detachFromTarget', { sessionId: oldSid }, null, inst.id) } catch {}
  }
  return { ok: true, targetId: id }
}

// 新建页签后等文档可读，避免紧接着的 eval 拿到空页面。
async function waitDocumentReady(inst, timeoutMs = 5000) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    try {
      if (await evalJs(inst, 'document.readyState === "complete" && !!document.body')) return true
    } catch {}
    await sleep(100)
  }
  return false
}

async function newPage(inst, args = {}) {
  const url = args.url || 'about:blank'
  const { targetId } = await send('Target.createTarget', { url, browserContextId: inst.contextId }, null, inst.id)
  if (args.switch !== false) {
    await attachTarget(inst, targetId)
    await waitDocumentReady(inst)
  }
  return { ok: true, targetId, url, switched: args.switch !== false }
}

async function navigate(inst, url, waitMs = DEFAULT_WAIT_MS, readyText = null, timeoutMs = DEFAULT_NAV_TIMEOUT_MS) {
  await leaveFrame(inst)
  // 慢页面可能让 Page.navigate 长时间不返回；超时后停止加载，把状态交给调用方判断。
  let timedOut = false
  const nav = cdp(inst, 'Page.navigate', { url }).catch(() => null)
  await Promise.race([nav, sleep(timeoutMs).then(() => { timedOut = true })])
  if (timedOut) {
    try { await cdp(inst, 'Page.stopLoading', {}) } catch {}
  }
  await sleep(waitMs)
  ensureOpen(inst)
  await refreshFrameTree(inst)
  // 等待超时不抛错，把结果交给调用方判断。
  const readyTextFound = readyText ? await waitForText(inst, readyText, DEFAULT_TIMEOUT_MS) : null
  return {
    ok: true,
    url,
    path: await evalJs(inst, 'location.pathname + location.search'),
    title: await evalJs(inst, 'document.title'),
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

async function saveStorage(inst, file) {
  const target = path.resolve(file)
  const cookies = (await send('Storage.getCookies', { browserContextId: inst.contextId }, null, inst.id)).cookies || []
  const storage = await evalMain(inst, `(() => ({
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

async function loadStorage(inst, file, url = null, timeoutMs = DEFAULT_NAV_TIMEOUT_MS) {
  const target = path.resolve(file)
  const state = JSON.parse(await fsp.readFile(target, 'utf8'))
  const cookies = (state.cookies || []).map(normalizeCookie)
  if (cookies.length) await send('Storage.setCookies', { cookies, browserContextId: inst.contextId }, null, inst.id)
  const targetUrl = url || state.url
  if (targetUrl) await navigate(inst, targetUrl, DEFAULT_WAIT_MS, null, timeoutMs)
  const origin = await evalMain(inst, 'location.origin')
  if (!state.origin || origin !== state.origin) {
    return { ok: false, path: target, url: targetUrl, rebuilt: false, error: `当前页面 origin 与保存时不一致：${origin} != ${state.origin}` }
  }
  await evalMain(inst, `(() => {
    const local = ${JSON.stringify(state.localStorage || {})};
    const session = ${JSON.stringify(state.sessionStorage || {})};
    for (const [k, v] of Object.entries(local)) localStorage.setItem(k, v);
    for (const [k, v] of Object.entries(session)) sessionStorage.setItem(k, v);
  })()`)
  await cdp(inst, 'Page.reload', { ignoreCache: false })
  await sleep(DEFAULT_WAIT_MS)
  ensureOpen(inst)
  return {
    ok: true,
    path: target,
    url: targetUrl,
    cookies: cookies.length,
    localStorageKeys: Object.keys(state.localStorage || {}).length,
    sessionStorageKeys: Object.keys(state.sessionStorage || {}).length,
  }
}

async function waitForText(inst, text, timeoutMs = DEFAULT_TIMEOUT_MS, deep = false) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    const t = await evalJs(inst, deep ? deepTextExpr() : 'document.body ? document.body.innerText : ""')
    if (t && t.includes(text)) return true
    await sleep(deep ? 300 : 500)
  }
  return false
}

// 元素存在、可见、隐藏、消失四种等待；隐藏包含元素不存在。
const VIS_EXPR = `const vis = (el) => { if (!el) return false; const s = getComputedStyle(el); return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length) && s.visibility !== 'hidden' && s.display !== 'none' }`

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
    if (await evalJs(inst, expr)) return true
    await sleep(200)
  }
  return false
}

async function waitForTextGone(inst, text, timeoutMs = DEFAULT_TIMEOUT_MS, deep = false) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    const t = await evalJs(inst, deep ? deepTextExpr() : 'document.body ? document.body.innerText : ""')
    if (!t || !t.includes(text)) return true
    await sleep(300)
  }
  return false
}

async function waitForSelector(inst, selector, timeoutMs = DEFAULT_TIMEOUT_MS, deep = false) {
  const expr = `(() => { ${deep ? DEEP_FNS : ''}; return !!${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(selector)}) })()`
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    if (await evalJs(inst, expr)) return true
    await sleep(300)
  }
  return false
}

// 页面内共用的空白归一化，多处定位逻辑复用同一份实现。
const PAGE_NORM_EXPR = `const norm = (s) => (s || '').replace(/\\s+/g, '')`

// 递归穿透 shadowRoot 查找；deep=true 时替代 document.querySelector。
const DEEP_FNS = `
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

// 操作结果统一带 ok / found；页面脚本直接给出 code 与 ok，result 保留原取值。
function status(r, extra = {}) {
  return { result: r.code, ok: r.ok, found: r.ok, ...extra }
}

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

async function pageTargetIds(inst) {
  const { targetInfos } = await send('Target.getTargets', {}, null, inst.id)
  return targetInfos.filter((t) => t.type === 'page' && t.browserContextId === inst.contextId).map((t) => t.targetId)
}

async function pageTargets(inst) {
  const { targetInfos } = await send('Target.getTargets', {}, null, inst.id)
  return targetInfos.filter((t) => t.type === 'page' && t.browserContextId === inst.contextId)
}

async function closePage(inst, targetId) {
  await send('Target.closeTarget', { targetId }, null, inst.id)
  if (targetId !== inst.targetId) return { ok: true, targetId }
  const rest = await pageTargetIds(inst)
  if (rest.length) {
    await attachTarget(inst, rest[0])
    return { ok: true, targetId, switchedTo: rest[0] }
  }
  for (const sid of [...inst.frameSessions.keys()]) await detachFrameSession(inst, sid)
  sessionOwner.delete(inst.sessionId)
  inst.sessionId = null
  inst.targetId = null
  inst.activeFrame = null
  return { ok: true, targetId, remaining: 0 }
}

async function targetTool(inst, args = {}) {
  const action = args.action
  if (action === 'list') return listTargets(inst)
  const targets = await pageTargets(inst)
  if (action === 'attach') {
    let target = null
    if (args.targetId) target = targets.find((t) => t.targetId === args.targetId)
    else if (args.latest) target = targets.find((t) => t.targetId !== inst.targetId)
    else if (args.urlContains) target = targets.find((t) => t.url.includes(args.urlContains))
    if (!target) {
      if (args.targetId) throw new Error('目标不存在或不是本实例的页面：' + args.targetId)
      throw new Error('找不到目标页签')
    }
    await attachTarget(inst, target.targetId)
    return { ok: true, targetId: target.targetId, url: target.url }
  }
  if (action === 'close') {
    const target = args.targetId
      ? targets.find((t) => t.targetId === args.targetId)
      : targets.find((t) => t.targetId === inst.targetId)
    if (!target) throw new Error('找不到要关闭的页签')
    return closePage(inst, target.targetId)
  }
  if (action === 'closeOthers') {
    const keep = args.targetId || inst.targetId
    if (!keep) throw new Error('没有保留页签')
    const ids = targets.filter((t) => t.targetId !== keep).map((t) => t.targetId)
    for (const id of ids) await send('Target.closeTarget', { targetId: id }, null, inst.id)
    return { ok: true, closed: ids, kept: keep }
  }
  throw new Error('action 需要 list、attach、close 或 closeOthers')
}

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

// 操作后等待：文本出现或选择器出现，超时返回 false，不抛错。
async function waitExpect(inst, args) {
  if (!args.expectText && !args.expectSelector) return undefined
  const timeoutMs = args.expectTimeoutMs ?? 5000
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    if (args.expectSelector) {
      const expr = `(() => { ${args.deep ? DEEP_FNS : ''}; return !!${args.deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.expectSelector)}) })()`
      if (await evalJs(inst, expr)) return true
    }
    if (args.expectText) {
      const text = args.deep
        ? await evalJs(inst, deepTextExpr())
        : await evalJs(inst, 'document.body ? document.body.innerText : ""')
      if (text && text.includes(args.expectText)) return true
    }
    await sleep(200)
  }
  return false
}

// 点击新开页签后自动切过去；只认点击后新出现的页面。
async function attachNewPage(inst, beforeIds) {
  const end = Date.now() + 2000
  while (Date.now() < end) {
    const ids = await pageTargetIds(inst)
    const fresh = ids.find((id) => !beforeIds.includes(id))
    if (fresh) {
      await attachTarget(inst, fresh)
      return { targetId: fresh }
    }
    await sleep(150)
  }
  return null
}

async function click(inst, args) {
  if (args.x !== undefined && args.y !== undefined) {
    await cdp(inst, 'Input.dispatchMouseEvent', { type: 'mousePressed', x: args.x, y: args.y, button: 'left', clickCount: 1 })
    await cdp(inst, 'Input.dispatchMouseEvent', { type: 'mouseReleased', x: args.x, y: args.y, button: 'left', clickCount: 1 })
    return status({ code: 'CLICKED', ok: true }, { x: args.x, y: args.y })
  }
  if (!args.selector && !args.text) throw new Error('click 需要 selector、text 或 x/y')
  const index = Number.isInteger(args.index) ? args.index : 0
  const beforeIds = args.switchNewTab ? await pageTargetIds(inst) : null
  const found = await evalJs(inst, clickFindExpr(args, !!args.trusted, index))
  const targetInfo = args.selector ? { selector: args.selector } : { text: args.text }
  if (!found || !found.matched) return { result: 'NOT_FOUND', ok: false, found: false, matches: 0, ...targetInfo }
  const base = { result: 'CLICKED', ok: true, found: true, matches: found.count, matched: found.matched, ...targetInfo }
  let switched = null
  if (found.clicked) {
    if (args.switchNewTab) switched = await attachNewPage(inst, beforeIds)
    const expectFound = await waitExpect(inst, args)
    return { ...base, mode: 'js', ...(switched ? { switched: true, newTargetId: switched.targetId } : {}), ...(expectFound === undefined ? {} : { expectFound }) }
  }
  if (inst.activeFrame) throw new Error('真实点击只支持主页面，先 browser_frame main')
  await cdp(inst, 'Input.dispatchMouseEvent', { type: 'mousePressed', x: found.x, y: found.y, button: 'left', clickCount: 1 })
  await cdp(inst, 'Input.dispatchMouseEvent', { type: 'mouseReleased', x: found.x, y: found.y, button: 'left', clickCount: 1 })
  if (args.switchNewTab) switched = await attachNewPage(inst, beforeIds)
  const expectFound = await waitExpect(inst, args)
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
  const r = await evalJs(inst, `(() => {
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
    await frameSend(inst, 'Input.insertText', { text })
  }
  if (enter) {
    await frameSend(inst, 'Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r' })
    await frameSend(inst, 'Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
  }
  let actual = r.editable
    ? await evalJs(inst, `(() => { const el = ${query}; return el ? (el.innerText || el.textContent || '') : '' })()`)
    : r.value
  if (r.editable) actual = actual.replace(/[\u200B-\u200D\uFEFF]/g, '')
  const expectFound = await waitExpect(inst, args)
  return { ...status(r), ...(actual === undefined ? {} : { text: actual }), ...(expectFound === undefined ? {} : { expectFound }) }
}

async function selectOption(inst, labelText, optionText, selector, deep = false) {
  const head = deep ? DEEP_FNS : ''
  const q = deep ? 'deepQuery' : 'document.querySelector'
  const collect = deep ? 'deepCollect' : '[...document.querySelectorAll]'
  const open = await evalJs(inst, `(() => {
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
  ensureOpen(inst)
  const picked = await evalJs(inst, `(() => {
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

async function nextPage(inst) {
  const r = await evalJs(inst, `(() => {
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
  ensureOpen(inst)
  return status(r)
}

async function screenshot(inst, filePath, fullPage = false) {
  const params = { format: 'jpeg', quality: 80, captureBeyondViewport: !!fullPage }
  const cap = await cdp(inst, 'Page.captureScreenshot', params)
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

async function scrollToFirstMark(inst, marks) {
  await evalJs(inst, `(() => {
    const pick = ${MARK_PICK_EXPR}
    for (const m of ${JSON.stringify(marks)}) {
      const el = pick(m)
      if (el) { el.scrollIntoView({ block: 'center' }); break }
    }
    return 'ok'
  })()`)
}

// 度量标记在文档与视口中的坐标，返回纯数据。
async function measureMarks(inst, marks) {
  return evalJs(inst, `(() => {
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
async function renderMarkLayer(inst, raw, useDocCoords) {
  await evalJs(inst, `(() => {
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
async function screenshotMarked(inst, args = {}) {
  if (inst.activeFrame) throw new Error('标记截图只支持主页面，先 browser_frame main')
  const filePath = args.path
  const marks = Array.isArray(args.marks) ? args.marks : []
  const fullPage = !!args.fullPage
  const crop = args.crop === 'marks'
  const margin = args.margin == null ? 24 : Number(args.margin)
  const numbered = args.numbered !== false
  if (!filePath) throw new Error('path 不能为空')
  if (!marks.length) throw new Error('marks 不能为空')

  if (!fullPage && !crop) {
    await scrollToFirstMark(inst, marks)
    await sleep(300)
  }

  const raw = await measureMarks(inst, marks)
  const { found, legend } = annotateMarks(raw, numbered)
  const useDocCoords = fullPage || crop

  await renderMarkLayer(inst, raw, useDocCoords)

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
    const cap = await cdp(inst, 'Page.captureScreenshot', params)
    await fsp.mkdir(path.dirname(filePath), { recursive: true })
    await fsp.writeFile(filePath, Buffer.from(cap.data, 'base64'))
  } finally {
    await evalJs(inst, `document.getElementById('__mcp_mark_layer')?.remove()`)
  }
  return { ok: true, path: filePath, bytes: fs.statSync(filePath).size, crop: params.clip || null, legend, marks: raw }
}

function hoverTextFindJs(text, tagHint) {
  return `(() => {
    ${PAGE_NORM_EXPR};
    const target = norm(${JSON.stringify(text)});
    const els = [...document.querySelectorAll(${JSON.stringify(tagHint || 'button,a,li,span,div')})];
    let el = els.find(e => norm(e.innerText) === target);
    if (!el) el = els.find(e => norm(e.innerText).includes(target) && e.offsetParent !== null);
    if (!el) return { found: false };
    el.scrollIntoView({ block: 'center' });
    const r = el.getBoundingClientRect();
    return { found: true, x: r.x + r.width / 2, y: r.y + r.height / 2 };
  })()`
}

async function hover(inst, args) {
  if (args.x !== undefined && args.y !== undefined) {
    await frameSend(inst, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x: args.x, y: args.y })
    return { ok: true, x: args.x, y: args.y }
  }
  const deep = !!args.deep
  const head = deep ? DEEP_FNS : ''
  const q = deep ? 'deepQuery' : 'document.querySelector'
  const collect = deep ? 'deepCollect' : '[...document.querySelectorAll]'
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
  const pos = await evalJs(inst, findExpr)
  if (!pos?.found) return { ok: false, found: false }
  if (inst.activeFrame) {
    await evalJs(inst, dispatchExpr)
    return { ok: true, found: true, mode: 'js' }
  }
  await cdp(inst, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x: pos.x, y: pos.y })
  return { ok: true, found: true, x: pos.x, y: pos.y }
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

function parseChord(chord) {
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

async function pressKey(inst, args) {
  const spec = parseChord(args.key)
  if (args.selector) {
    const deep = !!args.deep
    const focused = await evalJs(inst, `(() => { ${deep ? DEEP_FNS : ''}; const el=${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)}); if(!el) return false; el.focus(); return true })()`)
    if (!focused) throw new Error('元素不存在：' + args.selector)
  }
  const text = args.text !== undefined ? args.text : spec.text
  await frameSend(inst, 'Input.dispatchKeyEvent', {
    type: 'keyDown', key: spec.key, code: spec.code, windowsVirtualKeyCode: spec.vk, modifiers: spec.modifiers,
    ...(text ? { text } : {}),
  })
  await frameSend(inst, 'Input.dispatchKeyEvent', {
    type: 'keyUp', key: spec.key, code: spec.code, windowsVirtualKeyCode: spec.vk, modifiers: spec.modifiers,
  })
  return { ok: true, key: spec.key, modifiers: spec.modifiers }
}

async function frameList(inst) {
  const { frameTree } = await cdp(inst, 'Page.getFrameTree')
  const frames = []
  const active = inst.activeFrame?.frameId
  const walk = (node) => {
    frames.push({ frameId: node.frame.id, url: node.frame.url, name: node.frame.name || '', kind: 'same' })
    for (const child of node.childFrames || []) walk(child)
  }
  walk(frameTree)
  const { targetInfos } = await send('Target.getTargets', {}, null, inst.id)
  for (const t of targetInfos) {
    if (t.type === 'iframe' && t.browserContextId === inst.contextId) {
      frames.push({ frameId: t.targetId, url: t.url, name: '', kind: 'oopif' })
    }
  }
  return { ok: true, frames: frames.map((f) => ({ ...f, active: f.frameId === active })) }
}

async function waitForContext(inst, frameId, timeoutMs = 500) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    if (inst.contexts.has(frameId)) return inst.contexts.get(frameId)
    await sleep(50)
  }
  return null
}

async function frameAttach(inst, frameId) {
  if (!frameId) throw new Error('attach 需要 frameId')
  await leaveFrame(inst)
  const { targetInfos } = await send('Target.getTargets', {}, null, inst.id)
  const oopif = targetInfos.find((t) => t.targetId === frameId && t.type === 'iframe' && t.browserContextId === inst.contextId)
  if (oopif) {
    const { sessionId: sid } = await send('Target.attachToTarget', { targetId: frameId, flatten: true }, null, inst.id)
    sessionOwner.set(sid, inst)
    inst.frameSessions.set(sid, frameId)
    await send('Runtime.enable', {}, sid, inst.id)
    await send('Log.enable', {}, sid, inst.id)
    inst.activeFrame = { kind: 'oopif', frameId, sessionId: sid }
    frameOwner.set(frameId, inst.id)
    return { ok: true, frameId, kind: 'oopif' }
  }
  const contextId = await waitForContext(inst, frameId)
  if (!contextId) throw new Error('frame 不存在：' + frameId)
  inst.activeFrame = { kind: 'same', frameId, contextId }
  return { ok: true, frameId, kind: 'same' }
}

async function waitForResponse(inst, args = {}) {
  const timeoutMs = args.timeoutMs ?? 30000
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

async function screenshotElement(inst, args = {}) {
  if (inst.activeFrame) throw new Error('元素截图只支持主页面，先 browser_frame main')
  if (!args.selector) throw new Error('selector 不能为空')
  if (!args.path) throw new Error('path 不能为空')
  const rect = await evalJs(inst, `(() => {
    ${args.deep ? DEEP_FNS : ''}
    const el = ${args.deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)});
    if (!el) return null;
    el.scrollIntoView({ block: 'center' });
    const r = el.getBoundingClientRect();
    return { x: r.x + scrollX, y: r.y + scrollY, width: r.width, height: r.height };
  })()`)
  if (!rect) throw new Error('元素不存在：' + args.selector)
  const scale = Number(args.scale) > 0 ? Number(args.scale) : 1
  const params = {
    format: args.format === 'jpeg' ? 'jpeg' : 'png',
    clip: { x: rect.x, y: rect.y, width: Math.max(1, rect.width), height: Math.max(1, rect.height), scale },
    captureBeyondViewport: true,
  }
  if (params.format === 'jpeg') params.quality = 80
  const cap = await cdp(inst, 'Page.captureScreenshot', params)
  const target = path.resolve(args.path)
  await fsp.mkdir(path.dirname(target), { recursive: true })
  await fsp.writeFile(target, Buffer.from(cap.data, 'base64'))
  return { ok: true, path: target, bytes: fs.statSync(target).size, rect }
}

async function saveImage(inst, args = {}) {
  if (!args.selector) throw new Error('selector 不能为空')
  if (!args.path) throw new Error('path 不能为空')
  const info = await evalJs(inst, `(async () => {
    ${args.deep ? DEEP_FNS : ''}
    const el = ${args.deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)});
    if (!el) return { code: 'NOT_FOUND', ok: false };
    const toBase64 = (buffer) => {
      const bytes = new Uint8Array(buffer);
      let bin = '';
      for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
      return btoa(bin);
    };
    if (el.tagName === 'CANVAS') {
      const data = el.toDataURL('image/png');
      return { code: 'SAVED', ok: true, mime: 'image/png', data: data.slice(data.indexOf(',') + 1), width: el.width, height: el.height };
    }
    if (el.tagName !== 'IMG') return { code: 'NOT_IMAGE', ok: false, hint: '只支持 img 与 canvas' };
    const src = el.currentSrc || el.src || '';
    const size = { width: el.naturalWidth || 0, height: el.naturalHeight || 0 };
    if (src.startsWith('data:')) {
      const comma = src.indexOf(',');
      const meta = src.slice(5, comma);
      const mime = meta.split(';')[0] || 'application/octet-stream';
      return { code: 'SAVED', ok: true, mime, data: src.slice(comma + 1), ...size };
    }
    try {
      const resp = await fetch(src, { credentials: 'include' });
      if (!resp.ok) return { code: 'FETCH_FAILED', ok: false, status: resp.status };
      const mime = resp.headers.get('content-type') || 'application/octet-stream';
      return { code: 'SAVED', ok: true, mime, data: toBase64(await resp.arrayBuffer()), ...size };
    } catch (err) {
      return { code: 'FETCH_FAILED', ok: false, message: String(err && err.message || err) };
    }
  })()`)
  if (!info.ok) {
    if (info.code === 'NOT_FOUND') throw new Error('元素不存在：' + args.selector)
    if (info.code === 'NOT_IMAGE') throw new Error(info.hint)
    throw new Error('图片读取失败，可能跨域；可改用 browser_screenshot_element 的 scale 放大截图' + (info.status ? `（HTTP ${info.status}）` : ''))
  }
  const target = path.resolve(args.path)
  await fsp.mkdir(path.dirname(target), { recursive: true })
  await fsp.writeFile(target, Buffer.from(info.data, 'base64'))
  return { ok: true, path: target, bytes: fs.statSync(target).size, width: info.width, height: info.height, mime: info.mime }
}

// printToPDF 没有 format 参数，按英寸设置纸张。
const PAPER_SIZES = {
  a4: [8.27, 11.69],
  a3: [11.69, 16.54],
  a5: [5.83, 8.27],
  letter: [8.5, 11],
  legal: [8.5, 14],
}

async function pageToPdf(inst, args = {}) {
  if (!args.path) throw new Error('path 不能为空')
  const [paperWidth, paperHeight] = PAPER_SIZES[(args.format || 'A4').toLowerCase()] || PAPER_SIZES.a4
  const { data } = await cdp(inst, 'Page.printToPDF', {
    paperWidth,
    paperHeight,
    landscape: !!args.landscape,
    printBackground: !!args.printBackground,
  })
  const target = path.resolve(args.path)
  await fsp.mkdir(path.dirname(target), { recursive: true })
  await fsp.writeFile(target, Buffer.from(data, 'base64'))
  return { ok: true, path: target, bytes: fs.statSync(target).size }
}

async function findElements(inst, args = {}) {
  if (!args.selector) throw new Error('selector 不能为空')
  const deep = !!args.deep
  const limit = args.limit ?? 20
  const list = deep ? `deepCollect(${JSON.stringify(args.selector)})` : `[...document.querySelectorAll(${JSON.stringify(args.selector)})]`
  const result = await evalJs(inst, `(() => {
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

async function ocrElement(inst, args = {}) {
  if (!args.selector) throw new Error('selector 不能为空')
  const target = args.path || path.join(os.tmpdir(), `claude-ocr-${Date.now()}.png`)
  const shot = await screenshotElement(inst, { selector: args.selector, deep: !!args.deep, path: target })
  const ocr = await imageText({ path: shot.path, lang: args.lang, psm: args.psm })
  return { ok: true, path: shot.path, rect: shot.rect, text: ocr.text, chars: ocr.chars, lang: ocr.lang }
}

function browserInfo() {
  return {
    ok: true,
    version: PLUGIN_VERSION,
    chromium: CHROMIUM,
    chromiumExists: fs.existsSync(CHROMIUM),
    tesseract: TESSERACT,
    tesseractExists: fs.existsSync(TESSERACT),
    port: debugPort,
    profile: debugProfile,
    instances: [...instances.values()].map((i) => ({
      id: i.id,
      targetId: i.targetId,
      viewport: i.viewport,
      activeFrame: i.activeFrame ? { kind: i.activeFrame.kind, frameId: i.activeFrame.frameId } : null,
      consoleEntries: i.console.length,
      dialogs: i.dialogs.length,
      downloads: i.downloads.length,
    })),
  }
}

async function cookieTool(inst, args = {}) {
  const action = args.action || 'list'
  if (action === 'list') {
    const { cookies } = await send('Storage.getCookies', { browserContextId: inst.contextId }, null, inst.id)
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
    await send('Storage.setCookies', { cookies: [cookie], browserContextId: inst.contextId }, null, inst.id)
    return { ok: true, name: cookie.name, domain, path: cookie.path }
  }
  if (action === 'delete') {
    if (!args.name) throw new Error('delete 需要 name')
    const { cookies } = await send('Storage.getCookies', { browserContextId: inst.contextId }, null, inst.id)
    const normDomain = (d) => (d || '').replace(/^\./, '')
    const hits = cookies.filter((c) => c.name === args.name
      && (!args.domain || normDomain(c.domain) === normDomain(args.domain))
      && (!args.path || c.path === args.path))
    for (const c of hits) await cdp(inst, 'Network.deleteCookies', { name: c.name, domain: c.domain, path: c.path })
    return { ok: true, name: args.name, deleted: hits.length }
  }
  if (action === 'clear') {
    const { cookies } = await send('Storage.getCookies', { browserContextId: inst.contextId }, null, inst.id)
    for (const c of cookies) await cdp(inst, 'Network.deleteCookies', { name: c.name, domain: c.domain, path: c.path })
    return { ok: true, cleared: cookies.length }
  }
  throw new Error('action 需要 list、set、delete 或 clear')
}

async function waitDownload(inst, args = {}) {
  const filename = args.filename
  const timeoutMs = args.timeoutMs ?? 30000
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    if (inst.closed) throw new Error('实例已关闭')
    // 取最新一条已落盘记录，同名文件重复下载不会返回旧路径。
    for (let i = inst.downloads.length - 1; i >= 0; i--) {
      const d = inst.downloads[i]
      if (d.state === 'completed' && d.path && (!filename || d.filename === filename)) {
        return { ok: true, path: d.path, filename: d.filename, bytes: d.bytes }
      }
    }
    await sleep(200)
  }
  const current = inst.downloads.map((d) => `${d.filename}:${d.state}`).join('、') || '无'
  throw new Error(`等待下载超时：${filename || '任意文件'}（当前：${current}）`)
}

// 本地图片识别：直接调 tesseract，参数走数组，不经 shell。只出文字，不含布局与图形。
function imageText(args = {}) {
  if (!args.path) throw new Error('图片不存在：空路径')
  const target = path.resolve(args.path)
  if (!fs.existsSync(target)) throw new Error(`图片不存在：${target}`)
  const lang = args.lang || 'chi_sim+eng'
  const argv = [target, 'stdout', '-l', lang]
  if (args.psm !== undefined) argv.push('--psm', String(args.psm))
  return new Promise((resolve, reject) => {
    const child = spawn(TESSERACT, argv, { stdio: ['ignore', 'pipe', 'pipe'] })
    let out = ''
    let err = ''
    const timer = setTimeout(() => {
      child.kill('SIGKILL')
      reject(new Error(`OCR 超时（${OCR_TIMEOUT_MS}ms）`))
    }, OCR_TIMEOUT_MS)
    child.stdout.setEncoding('utf8')
    child.stderr.setEncoding('utf8')
    child.stdout.on('data', (chunk) => { out += chunk })
    child.stderr.on('data', (chunk) => { err += chunk })
    child.on('error', (e) => {
      clearTimeout(timer)
      if (e.code === 'ENOENT') reject(new Error('未安装 tesseract，先运行 sudo apt install tesseract-ocr tesseract-ocr-chi-sim'))
      else reject(e)
    })
    child.on('close', (code) => {
      clearTimeout(timer)
      if (code !== 0) return reject(new Error(err.trim() || `tesseract 退出码 ${code}`))
      const text = out.replace(/\r\n/g, '\n').trimEnd()
      resolve({ ok: true, path: target, lang, text, chars: text.length })
    })
  })
}

async function uploadFile(inst, selector, filePath, deep = false) {
  const obj = await evalJs(inst, `(() => { ${deep ? DEEP_FNS : ''}; return ${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(selector)}) })()`, false)
  if (!obj || !obj.objectId) throw new Error('文件输入框未找到：' + selector)
  await frameSend(inst, 'DOM.setFileInputFiles', { files: [filePath], objectId: obj.objectId })
  return { ok: true, selector, filePath }
}

// 除启动与关闭外，工具都按实例寻址；单实例可不传，多实例必须传。
const INSTANCE_ID_SCHEMA = { type: 'string', description: '浏览器实例号，browser_launch 返回；多实例时必填' }

// 工具注册表：schema 与执行逻辑同处一条，tools/list 与调用分发都从这里派生。
const registry = [
  {
    name: 'browser_launch',
    description: '新建一个隔离的浏览器实例，返回 instanceId；重复调用得到多个互不共享登录态的实例',
    inputSchema: {
      type: 'object',
      properties: {
        width: { type: 'number' },
        height: { type: 'number' },
        port: { type: 'number' },
        storage: { type: 'string', description: '启动后载入的登录态文件路径' },
      },
    },
    run: (inst, args) => launchInstance(args),
  },
  {
    name: 'browser_navigate',
    description: '打开 URL，可等待指定文本出现；慢页面超时后停止加载并返回 timedOut',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        url: { type: 'string' },
        waitMs: { type: 'number', description: '导航后固定等待毫秒，默认 2000' },
        readyText: { type: 'string' },
        timeoutMs: { type: 'number', description: '导航超时毫秒，超时后停止加载，默认 30000' },
      },
      required: ['url'],
    },
    run: (inst, args) => navigate(inst, args.url, args.waitMs ?? DEFAULT_WAIT_MS, args.readyText, args.timeoutMs ?? DEFAULT_NAV_TIMEOUT_MS),
  },
  {
    name: 'browser_click',
    description: '点击元素：按 selector、按可见文字或按坐标',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        selector: { type: 'string' },
        text: { type: 'string' },
        tags: { type: 'string' },
        x: { type: 'number' },
        y: { type: 'number' },
        deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
        trusted: { type: 'boolean', description: '用真实鼠标点击，可触发新页签；target="_blank" 链接自动使用' },
        index: { type: 'number', description: '多个候选时选第几个，从 0 开始' },
        switchNewTab: { type: 'boolean', description: '点击打开新页签后自动切换过去' },
        expectText: { type: 'string', description: '点击后等待页面出现该文字' },
        expectSelector: { type: 'string', description: '点击后等待该选择器出现' },
        expectTimeoutMs: { type: 'number', description: '操作后等待超时，默认 5000' },
      },
    },
    run: (inst, args) => click(inst, args),
  },
  {
    name: 'browser_type',
    description: '向输入框写入文本（触发 input/change）',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        selector: { type: 'string' },
        text: { type: 'string' },
        clear: { type: 'boolean' },
        enter: { type: 'boolean' },
        deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
        expectText: { type: 'string', description: '输入后等待页面出现该文字' },
        expectSelector: { type: 'string', description: '输入后等待该选择器出现' },
        expectTimeoutMs: { type: 'number', description: '操作后等待超时，默认 5000' },
      },
      required: ['selector', 'text'],
    },
    run: (inst, args) => typeText(inst, args),
  },
  {
    name: 'browser_wait_for_response',
    description: '等待某个接口响应；可按 URL 子串与状态码匹配，调用前已到达的响应也能命中，超时报错并列出最近响应',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        urlContains: { type: 'string', description: 'URL 子串' },
        status: { type: 'number', description: 'HTTP 状态码，精确匹配' },
        timeoutMs: { type: 'number', description: '默认 30000' },
      },
    },
    run: (inst, args) => waitForResponse(inst, args),
  },
  {
    name: 'browser_screenshot_element',
    description: '只截指定元素并存到本地路径；支持主页面，先滚入视野再按元素矩形裁剪',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        selector: { type: 'string' },
        path: { type: 'string' },
        format: { type: 'string', enum: ['png', 'jpeg'], description: '默认 png' },
        scale: { type: 'number', description: '输出放大倍数，默认 1；二维码等小元素可设 2 到 4' },
        deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
      },
      required: ['selector', 'path'],
    },
    run: (inst, args) => screenshotElement(inst, args),
  },
  {
    name: 'browser_save_image',
    description: '按原图尺寸保存 img 或 canvas 的内容，不改分辨率；适合二维码、验证码、图表，跨域图片可能失败',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        selector: { type: 'string' },
        path: { type: 'string' },
        deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
      },
      required: ['selector', 'path'],
    },
    run: (inst, args) => saveImage(inst, args),
  },
  {
    name: 'browser_pdf',
    description: '把当前页面打印为 PDF 并保存',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        path: { type: 'string' },
        landscape: { type: 'boolean' },
        printBackground: { type: 'boolean' },
        format: { type: 'string', description: '纸张尺寸，默认 A4' },
      },
      required: ['path'],
    },
    run: (inst, args) => pageToPdf(inst, args),
  },
  {
    name: 'browser_cookie',
    description: '读写本实例上下文的 cookie：list 支持按 name/domain 过滤，set 需要 name、value 与 domain 或 url，delete 按 name，clear 清空',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        action: { type: 'string', enum: ['list', 'set', 'delete', 'clear'], description: '默认 list' },
        name: { type: 'string' },
        value: { type: 'string' },
        domain: { type: 'string', description: '不传时从 url 取主机名' },
        path: { type: 'string', description: '默认 /' },
        url: { type: 'string' },
        secure: { type: 'boolean' },
        httpOnly: { type: 'boolean' },
        sameSite: { type: 'string', description: 'Strict、Lax 或 None' },
        expires: { type: 'number', description: 'Unix 秒级过期时间' },
      },
      required: ['action'],
    },
    run: (inst, args) => cookieTool(inst, args),
  },
  {
    name: 'browser_hover',
    description: '悬停元素：按 selector、可见文字或坐标；iframe 内退化为派发鼠标事件，CSS :hover 菜单可能不生效',
    inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, selector: { type: 'string' }, text: { type: 'string' }, tags: { type: 'string' }, x: { type: 'number' }, y: { type: 'number' } } },
    run: (inst, args) => hover(inst, args),
  },
  {
    name: 'browser_key',
    description: '发送按键或组合键，如 Ctrl+A、Shift+Tab、Escape、ArrowDown；可先聚焦指定元素',
    inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, key: { type: 'string' }, selector: { type: 'string' }, deep: { type: 'boolean', description: '穿透 Shadow DOM 聚焦' }, text: { type: 'string', description: '覆盖可打印键写入的文字' } }, required: ['key'] },
    run: (inst, args) => pressKey(inst, args),
  },
  {
    name: 'browser_select',
    description: '选择下拉选项：支持原生 select 与自定义下拉，按字段标签与选项文字定位',
    inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, labelText: { type: 'string' }, optionText: { type: 'string' }, selector: { type: 'string' }, deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' } }, required: ['labelText', 'optionText'] },
    run: (inst, args) => selectOption(inst, args.labelText, args.optionText, args.selector, !!args.deep),
  },
  {
    name: 'browser_next_page',
    description: '点击分页“下一页”：按 aria-label、title、文字与常见分页类名查找',
    inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA } },
    run: (inst) => nextPage(inst),
  },
  {
    name: 'browser_wait_for',
    description: '等待文字出现或消失、元素存在或不存在、元素可见或隐藏',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        text: { type: 'string', description: '等待这段文字出现' },
        textGone: { type: 'string', description: '等待这段文字消失' },
        selector: { type: 'string' },
        state: { type: 'string', enum: ['attached', 'detached', 'visible', 'hidden'], description: '配合 selector：存在、不存在、可见、隐藏' },
        deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
        timeoutMs: { type: 'number' },
      },
    },
    run: async (inst, args) => {
      let found
      if (args.textGone) found = await waitForTextGone(inst, args.textGone, args.timeoutMs ?? DEFAULT_TIMEOUT_MS, !!args.deep)
      else if (args.selector && args.state) found = await waitForState(inst, args.selector, args.state, args.timeoutMs ?? DEFAULT_TIMEOUT_MS, !!args.deep)
      else if (args.selector) found = await waitForSelector(inst, args.selector, args.timeoutMs ?? DEFAULT_TIMEOUT_MS, !!args.deep)
      else if (args.text) found = await waitForText(inst, args.text, args.timeoutMs ?? DEFAULT_TIMEOUT_MS, !!args.deep)
      else throw new Error('需要 text、textGone 或 selector')
      return { found, ok: found, ...(args.state ? { state: args.state } : {}) }
    },
  },
  {
    name: 'browser_text',
    description: '读取页面或指定元素的 innerText',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        selector: { type: 'string' },
        deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
        maxChars: { type: 'number', description: '最大返回字符数，默认 20000，0 不截断' },
      },
    },
    run: async (inst, args) => {
      let value
      if (args.selector) {
        const deep = !!args.deep
        value = await evalJs(inst, `(() => { ${deep ? DEEP_FNS : ''}; const el=${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)}); return el?el.innerText:null })()`)
      } else {
        value = await evalJs(inst, 'document.body ? document.body.innerText : ""')
      }
      const maxChars = args.maxChars ?? 20000
      if (typeof value === 'string' && maxChars > 0 && value.length > maxChars) {
        return `${value.slice(0, maxChars)}\n…[已截断：共 ${value.length} 字符]`
      }
      return value
    },
  },
  {
    name: 'browser_eval',
    description: '在页面执行 JS 并返回结果；结果过大时截断，返回 preview',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        expression: { type: 'string' },
        maxChars: { type: 'number', description: '返回文本最大字符数，默认 20000，0 表示不截断' },
      },
      required: ['expression'],
    },
    run: async (inst, args) => clampEvalResult(await evalJs(inst, args.expression), args.maxChars ?? DEFAULT_EVAL_MAX_CHARS),
  },
  {
    name: 'browser_screenshot',
    description: '截图保存到本地路径；需要红框/文字标注时优先用 browser_screenshot_marked',
    inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, path: { type: 'string' }, fullPage: { type: 'boolean' } }, required: ['path'] },
    run: (inst, args) => screenshot(inst, args.path, args.fullPage),
  },
  {
    name: 'browser_screenshot_marked',
    description: '截图并在目标位置画红框、写文字标注；marks 支持 selector 或按可见文字定位',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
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
    run: (inst, args) => screenshotMarked(inst, args),
  },
  {
    name: 'browser_scroll',
    description: '滚动：坐标或元素滚入视野',
    inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, x: { type: 'number' }, y: { type: 'number' }, selector: { type: 'string' }, deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' } } },
    run: async (inst, args) => {
      if (args.selector) {
        const deep = !!args.deep
        const r = await evalJs(inst, `(() => { ${deep ? DEEP_FNS : ''}; const el=${deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)}); if(!el) return { code: 'NOT_FOUND', ok: false }; el.scrollIntoView({block:'center'}); return { code: 'SCROLLED', ok: true }; })()`)
        return status(r, { selector: args.selector })
      }
      await evalJs(inst, `window.scrollBy(${args.x || 0}, ${args.y || 0})`)
      return { ok: true }
    },
  },
  {
    name: 'browser_upload',
    description: '给 input[type=file] 设置本地文件',
    inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, selector: { type: 'string' }, filePath: { type: 'string' }, deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' } }, required: ['selector', 'filePath'] },
    run: (inst, args) => uploadFile(inst, args.selector, args.filePath, !!args.deep),
  },
  {
    name: 'browser_set_storage',
    description: '写入 sessionStorage/localStorage（用于登录态注入）',
    inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, type: { type: 'string', enum: ['session', 'local'] }, key: { type: 'string' }, value: { type: 'string' } }, required: ['type', 'key', 'value'] },
    run: async (inst, args) => {
      const store = args.type === 'local' ? 'localStorage' : 'sessionStorage'
      await evalMain(inst, `${store}.setItem(${JSON.stringify(args.key)}, ${JSON.stringify(args.value)})`)
      return { ok: true, type: args.type, key: args.key }
    },
  },
  {
    name: 'browser_save_storage',
    description: '把当前页面的 Cookie、localStorage、sessionStorage 保存为 JSON，供下次启动恢复登录态',
    inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, path: { type: 'string', description: '保存文件路径' } }, required: ['path'] },
    run: (inst, args) => saveStorage(inst, args.path),
  },
  {
    name: 'browser_load_storage',
    description: '读取 browser_save_storage 的文件，恢复 Cookie 后打开原 URL，并写回 localStorage/sessionStorage',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        path: { type: 'string', description: '保存文件路径' },
        url: { type: 'string', description: '覆盖保存时的 URL' },
        timeoutMs: { type: 'number', description: '导航超时毫秒，默认 30000' },
      },
      required: ['path'],
    },
    run: (inst, args) => loadStorage(inst, args.path, args.url ?? null, args.timeoutMs ?? DEFAULT_NAV_TIMEOUT_MS),
  },
  {
    name: 'browser_new_page',
    description: '在本实例新建标签页，默认立即切换过去；用于摆脱弹窗拦截或并行多页',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        url: { type: 'string', description: '默认 about:blank' },
        switch: { type: 'boolean', description: '是否切换为当前页面，默认 true' },
      },
    },
    run: (inst, args) => newPage(inst, args),
  },
  {
    name: 'browser_target',
    description: '列出页面标签或切换到指定标签（页面新开标签后使用）',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        action: { type: 'string', enum: ['list', 'attach', 'close', 'closeOthers'] },
        targetId: { type: 'string' },
        latest: { type: 'boolean', description: 'attach 时切到最新页签' },
        urlContains: { type: 'string', description: 'attach 时按 URL 子串选择' },
      },
      required: ['action'],
    },
    run: (inst, args) => targetTool(inst, args),
  },
  {
    name: 'browser_frame',
    description: '列出、进入或退出 iframe：同源用执行上下文，跨域用独立会话；进入后文本、点击、输入等 JS 工具自动作用于该 frame',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        action: { type: 'string', enum: ['list', 'attach', 'main'], description: 'list 列出，attach 进入指定 frame，main 回主页面' },
        frameId: { type: 'string', description: 'attach 时的 frame 标识，取自 list' },
      },
      required: ['action'],
    },
    run: async (inst, args) => {
      if (args.action === 'list') return frameList(inst)
      if (args.action === 'attach') return frameAttach(inst, args.frameId)
      if (args.action === 'main') {
        await leaveFrame(inst)
        return { ok: true, frameId: inst.mainFrameId, kind: 'main' }
      }
      throw new Error('action 需要 list、attach 或 main')
    },
  },
  {
    name: 'browser_downloads',
    description: '查看本实例触发的下载列表，含文件名、状态与落盘路径',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        action: { type: 'string', enum: ['list', 'clear'], description: '默认 list' },
      },
    },
    run: (inst, args) => {
      if (args.action === 'clear') {
        inst.downloads.length = 0
        for (const [guid, owner] of downloadOwner) if (owner === inst) downloadOwner.delete(guid)
        return { ok: true, cleared: true }
      }
      return { ok: true, downloads: inst.downloads }
    },
  },
  {
    name: 'browser_wait_download',
    description: '等待下载完成并返回文件路径；可指定文件名，超时报错并列出当前下载',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        filename: { type: 'string', description: '按建议文件名精确匹配' },
        timeoutMs: { type: 'number', description: '默认 30000' },
      },
    },
    run: (inst, args) => waitDownload(inst, args),
  },
  {
    name: 'browser_dialog',
    description: '设置弹窗处理策略（默认接受）并查看历史：alert、confirm、prompt、beforeunload',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        action: { type: 'string', enum: ['accept', 'dismiss', 'list', 'clear'], description: 'accept/dismiss 设置策略，list 查看，clear 清空历史' },
        promptText: { type: 'string', description: 'prompt 弹窗接受时填入的文字' },
      },
      required: ['action'],
    },
    run: (inst, args) => {
      const action = args.action || 'list'
      if (action === 'accept' || action === 'dismiss') {
        inst.dialogPolicy = { accept: action === 'accept', promptText: args.promptText ?? null }
        return { ok: true, policy: inst.dialogPolicy }
      }
      if (action === 'clear') {
        inst.dialogs.length = 0
        return { ok: true, cleared: true }
      }
      return { ok: true, policy: inst.dialogPolicy, dialogs: inst.dialogs }
    },
  },
  {
    name: 'browser_find',
    description: '按选择器列出候选元素摘要：标签、文本、链接、class、可见性与矩形；支持穿透 Shadow DOM',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        selector: { type: 'string' },
        deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
        limit: { type: 'number', description: '最多返回多少个，默认 20' },
      },
      required: ['selector'],
    },
    run: (inst, args) => findElements(inst, args),
  },
  {
    name: 'browser_ocr',
    description: '截取指定元素后调用 tesseract 识别文字，一步拿到元素文本图与 OCR 结果',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        selector: { type: 'string' },
        deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
        path: { type: 'string', description: '截图保存路径，默认临时目录' },
        lang: { type: 'string', description: '默认 chi_sim+eng' },
        psm: { type: 'number' },
      },
      required: ['selector'],
    },
    run: (inst, args) => ocrElement(inst, args),
  },
  {
    name: 'browser_info',
    description: '查看插件版本、Chromium 与 tesseract 路径及存在性、调试端口、profile 与实例摘要，用于排查连接问题',
    inputSchema: { type: 'object', properties: {} },
    run: () => browserInfo(),
  },
  {
    name: 'browser_console',
    description: '读取或清空当前实例的控制台输出、未捕获异常与资源加载失败记录（最多保留 200 条）',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        action: { type: 'string', enum: ['list', 'clear'], description: '默认 list' },
        limit: { type: 'number', description: '返回最近多少条，默认 50' },
      },
    },
    run: (inst, args) => {
      if ((args.action || 'list') === 'clear') {
        inst.console.length = 0
        return { ok: true, cleared: true }
      }
      const limit = args.limit ?? 50
      return { ok: true, total: inst.console.length, entries: inst.console.slice(-limit) }
    },
  },
  {
    name: 'browser_image_text',
    description: '用本机 tesseract 识别本地图片文字，返回纯文本；不需要浏览器实例，只出文字，不描述布局与图形',
    inputSchema: {
      type: 'object',
      properties: {
        path: { type: 'string', description: '本地图片路径' },
        lang: { type: 'string', description: '识别语言，默认 chi_sim+eng' },
        psm: { type: 'number', description: 'tesseract 页面分割模式，透传 --psm' },
      },
      required: ['path'],
    },
    run: (inst, args) => imageText(args),
  },
  {
    name: 'browser_close',
    description: '关闭一个实例（传 instanceId）或全部实例（all: true）；关闭实例会立即中止其未完成的调用',
    inputSchema: {
      type: 'object',
      properties: {
        instanceId: INSTANCE_ID_SCHEMA,
        all: { type: 'boolean', description: '关闭全部实例并结束 Chromium 进程' },
        saveStorage: { type: 'string', description: '关闭前把登录态保存到该文件' },
      },
    },
    run: (inst, args) => closeTool(args),
  },
]

const tools = registry.map(({ name, description, inputSchema }) => ({ name, description, inputSchema }))
const toolByName = new Map(registry.map((t) => [t.name, t]))

async function runTool(inst, name, args = {}) {
  const tool = toolByName.get(name)
  if (!tool) throw new Error('未知工具：' + name)
  if (!instances.has(inst.id)) throw new Error('实例已关闭')
  if (!inst.targetId && name !== 'browser_new_page' && name !== 'browser_close') {
    throw new Error('实例没有可用页面，先调用 browser_new_page')
  }
  return tool.run(inst, args)
}

// 工具按实例排队；启动与关闭不排队，关闭要能立即取消在途调用。
async function dispatchTool(name, args = {}) {
  if (name === 'browser_launch') return launchInstance(args)
  if (name === 'browser_close') return closeTool(args)
  if (name === 'browser_image_text') return imageText(args)
  if (name === 'browser_info') return browserInfo()
  if (name === 'browser_wait_download') {
    if (!ws) throw new Error('浏览器未启动，先调用 browser_launch')
    const id = resolveInstanceId([...instances.keys()], args.instanceId)
    return waitDownload(instances.get(id), args)
  }
  if (name === 'browser_wait_for_response') {
    if (!ws) throw new Error('浏览器未启动，先调用 browser_launch')
    const id = resolveInstanceId([...instances.keys()], args.instanceId)
    return waitForResponse(instances.get(id), args)
  }
  if (!ws) throw new Error('浏览器未启动，先调用 browser_launch')
  const id = resolveInstanceId([...instances.keys()], args.instanceId)
  const inst = instances.get(id)
  const result = inst.queue.then(() => runTool(inst, name, args))
  inst.queue = result.catch(() => {})
  return result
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
      const result = await dispatchTool(name, args)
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

// 消息各自独立处理：同一实例内由实例队列串行，不同实例并行。
function startServer() {
  let buffer = ''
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
      handleMessage(msg)
    }
  })
  process.stdin.resume()
  process.on('SIGTERM', async () => { await closeProcess(); process.exit(0) })
}

// 作为入口运行时才接管 stdio；被测试导入时不启动服务。
const entryPath = process.argv[1] ? path.resolve(process.argv[1]) : ''
if (entryPath === fileURLToPath(import.meta.url)) startServer()

export { annotateMarks, isPortFreeAll, planCrop, registry, resolveInstanceId, status, symbols }
