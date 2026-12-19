/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:39:07
 * @FilePath: \plugins\browser\mcp\core\manager.mjs
 * @Description: 浏览器进程、CDP 连接与实例生命周期管理
 */

// 浏览器进程、CDP 连接与实例生命周期的唯一所有者。
// 持有可变状态；工具模块按依赖注入拿到本对象，不直接持有进程或 WebSocket。

import { spawn } from 'node:child_process'
import fsp from 'node:fs/promises'
import path from 'node:path'

import {
  CHROMIUM, DEBUG_PORT, PROFILE, SEND_TIMEOUT_MS,
  assertChromium, isPortFreeAll, pickFreePorts, probeVersion, resolveDisplayEnv, sleep,
} from './config.mjs'

export function createBrowserManager() {
  let proc = null
  let ws = null
  let debugPort = null
  let procHeadless = null
  let processStarting = null
  let instanceSeq = 0
  let generation = 0
  let seq = 0
  let debugProfile = null
  const instances = new Map()
  const pending = new Map()
  const sessionOwner = new Map()
  const frameOwner = new Map()
  const downloadOwner = new Map()

  // 通道断开时回收全部未结算命令，避免调用永久挂起。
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

  async function spawnChrome(port, width, height, headless) {
    // profile 按端口隔离，避免删掉其他会话正在使用的目录，也避免 Chromium 单实例锁转到旧进程后退出。
    const profile = `${PROFILE}-${port}`
    debugProfile = profile
    await fsp.rm(profile, { recursive: true, force: true })
    const modeArgs = headless
      ? ['--headless=new', '--hide-scrollbars']
      : []
    const env = headless ? process.env : resolveDisplayEnv()
    if (!headless && !env) throw new Error('有头模式需要 DISPLAY 或 WAYLAND_DISPLAY；未找到可用显示，请先设置 DISPLAY')
    proc = spawn(CHROMIUM, [
      ...modeArgs, '--no-sandbox', '--no-first-run', '--no-default-browser-check', '--disable-gpu', '--disable-dev-shm-usage',
      '--force-device-scale-factor=1',
      '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
      '--disable-backgrounding-occluded-windows', '--disable-features=CalculateNativeWinOcclusion',
      `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
      `--window-size=${width},${height}`, 'about:blank',
    ], { stdio: process.env.BROWSER_DEBUG ? ['ignore', 'ignore', 'inherit'] : ['ignore', 'ignore', 'ignore'], env })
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
    if (processAlive()) {
      // 有头/无头是进程级启动参数，同一进程内不能混用。
      if (args.headless !== undefined && !!args.headless !== procHeadless) {
        throw new Error(`浏览器进程当前为${procHeadless ? '无头' : '有头'}模式；切换模式需先 browser_close({all:true}) 再重新 launch`)
      }
      return { port: debugPort, headless: procHeadless }
    }
    if (proc) await closeProcess()
    if (processStarting) return processStarting
    processStarting = startProcess(args).finally(() => { processStarting = null })
    return processStarting
  }

  async function startProcess(args = {}) {
    assertChromium()
    const headless = args.headless !== false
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
        const ver = await spawnChrome(port, width, height, headless)
        await connectWs(ver.webSocketDebuggerUrl)
        debugPort = port
        procHeadless = headless
        return { port, headless }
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

  async function enableDomains(inst) {
    await cdp(inst, 'Page.enable')
    await cdp(inst, 'Runtime.enable')
    await cdp(inst, 'DOM.enable')
    await cdp(inst, 'Network.enable')
    await cdp(inst, 'Log.enable')
    await cdp(inst, 'Emulation.setDeviceMetricsOverride', {
      width: inst.viewport.width, height: inst.viewport.height, deviceScaleFactor: 1, mobile: false,
    })
  }

  // 每个实例一个隔离浏览器上下文，cookie 与本地存储互不可见。
  async function launchInstance(args = {}) {
    const { port, headless } = await ensureProcess(args)
    if (args.headless !== undefined && !!args.headless !== headless) {
      throw new Error(`浏览器进程当前为${headless ? '无头' : '有头'}模式；切换模式需先 browser_close({all:true}) 再重新 launch`)
    }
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
      await enableDomains(inst)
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
      return { inst, port, headless }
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
    proc = null; ws = null; debugPort = null; procHeadless = null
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

  async function listFrames(inst) {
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

  async function attachFrame(inst, frameId) {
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

  function clearDownloads(inst) {
    inst.downloads.length = 0
    for (const [guid, owner] of downloadOwner) if (owner === inst) downloadOwner.delete(guid)
  }

  return {
    send,
    cdp,
    ensureOpen,
    evalJs,
    evalMain,
    frameSend,
    launchInstance,
    closeInstance,
    closeProcess,
    listFrames,
    attachFrame,
    leaveFrame,
    refreshFrameTree,
    detachFrameSession,
    enableDomains,
    clearDownloads,
    bindSession: (inst, sid) => sessionOwner.set(sid, inst),
    unbindSession: (sid) => sessionOwner.delete(sid),
    getInstance: (id) => instances.get(id),
    hasInstances: () => instances.size > 0,
    listInstances: () => [...instances.values()],
    instanceIds: () => [...instances.keys()],
    state: () => ({ port: debugPort, headless: procHeadless, profile: debugProfile, generation }),
  }
}
