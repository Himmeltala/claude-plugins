// 基础设施层：连接正在运行的 Chromium 调试端口，提供最少的 CDP 能力。
// 依赖 MCP 启动的浏览器进程；不自己启动浏览器。

const HOST = '127.0.0.1'
const DEFAULT_PORT = 9444
const SEND_TIMEOUT_MS = 30000

export class CdpError extends Error {
  constructor(message, { code = 'cdp' } = {}) {
    super(message)
    this.name = 'CdpError'
    this.code = code
  }
}

function baseUrl(port) {
  return `http://${HOST}:${port}`
}

export function resolvePort(value) {
  const port = Number(value ?? process.env.BROWSER_PORT ?? DEFAULT_PORT)
  if (!Number.isInteger(port) || port <= 0) throw new CdpError(`调试端口不合法：${value}`, { code: 'args' })
  return port
}

export async function probe(port) {
  try {
    const res = await fetch(`${baseUrl(port)}/json/version`, { signal: AbortSignal.timeout(3000) })
    if (!res.ok) return null
    return await res.json()
  } catch {
    return null
  }
}

export async function listPages(port) {
  const res = await fetch(`${baseUrl(port)}/json`, { signal: AbortSignal.timeout(3000) })
  if (!res.ok) throw new CdpError(`读取页面列表失败：HTTP ${res.status}`)
  return (await res.json()).filter((t) => t.type === 'page')
}

function pickPage(pages, match) {
  if (!pages.length) throw new CdpError('没有可用页签，先调用 browser_launch', { code: 'browser' })
  if (!match) return pages[0]
  return pages.find((p) => p.url.includes(match)) || pages[0]
}

/**
 * 连接一个页签。match 用于优先选中包含指定片段的页签，例如 item.htm。
 * 返回的 eval 直接给出返回值，异常会转成 CdpError。
 */
export async function attachPage({ port = DEFAULT_PORT, match = '' } = {}) {
  if (typeof WebSocket !== 'function') {
    throw new CdpError('当前 Node 不支持内置 WebSocket，需要 Node 22 或更高版本', { code: 'env' })
  }
  const page = pickPage(await listPages(port), match)
  const ws = new WebSocket(page.webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true })
    ws.addEventListener('error', () => reject(new CdpError(`连接页签失败：${page.url}`, { code: 'browser' })), { once: true })
  })

  let seq = 0
  const pending = new Map()
  ws.addEventListener('message', (event) => {
    let msg
    try { msg = JSON.parse(event.data) } catch { return }
    const entry = pending.get(msg.id)
    if (!entry) return
    pending.delete(msg.id)
    if (msg.error) entry.reject(new CdpError(`${msg.error.message} (${msg.error.code})`, { code: 'cdp' }))
    else entry.resolve(msg.result)
  })

  function send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++seq
      const timer = setTimeout(() => {
        pending.delete(id)
        reject(new CdpError(`CDP 超时：${method}`, { code: 'timeout' }))
      }, SEND_TIMEOUT_MS)
      pending.set(id, {
        resolve: (v) => { clearTimeout(timer); resolve(v) },
        reject: (e) => { clearTimeout(timer); reject(e) },
      })
      ws.send(JSON.stringify({ id, method, params }))
    })
  }

  async function evalJs(expression) {
    const result = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
    if (result.exceptionDetails) {
      const text = result.exceptionDetails.exception?.description || result.exceptionDetails.text
      throw new CdpError(`页面脚本失败：${text}`, { code: 'page' })
    }
    return result.result.value
  }

  async function navigate(url) {
    await send('Page.navigate', { url })
  }

  async function waitFor(expression, { timeoutMs = 15000, intervalMs = 400 } = {}) {
    const deadline = Date.now() + timeoutMs
    let last = null
    while (Date.now() < deadline) {
      try { last = await evalJs(expression) } catch { last = null }
      if (last) return last
      await new Promise((r) => setTimeout(r, intervalMs))
    }
    throw new CdpError(`等待页面状态超时：${expression.slice(0, 80)}`, { code: 'timeout' })
  }

  return { page, send, eval: evalJs, navigate, waitFor, close: () => ws.close() }
}

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
