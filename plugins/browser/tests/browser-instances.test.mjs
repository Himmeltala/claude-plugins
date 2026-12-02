import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import fs from 'node:fs'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const SERVER = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../mcp/browser-server.mjs')
const CHROMIUM = process.env.CHROMIUM_BIN || '/usr/bin/chromium'
const hasChromium = fs.existsSync(CHROMIUM)

function parseResult(result) {
  const text = result?.content?.[0]?.text
  if (text === undefined) return result
  try { return JSON.parse(text) } catch { return text }
}

async function startServer(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-mcp-test-'))
  const port = 9500 + (process.pid % 400)
  const child = spawn(process.execPath, [SERVER], {
    env: {
      ...process.env,
      CHROMIUM_BIN: CHROMIUM,
      BROWSER_PROFILE: path.join(dir, 'profile'),
      BROWSER_PORT: String(port),
    },
    stdio: ['pipe', 'pipe', 'pipe'],
  })
  t.after(async () => {
    child.kill('SIGTERM')
    await new Promise((res) => child.once('exit', res))
    fs.rmSync(dir, { recursive: true, force: true })
  })

  let buf = ''
  let id = 0
  const waits = new Map()
  child.stdout.setEncoding('utf8')
  child.stdout.on('data', (chunk) => {
    buf += chunk
    let i
    while ((i = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, i)
      buf = buf.slice(i + 1)
      if (!line.trim()) continue
      const msg = JSON.parse(line)
      const wait = waits.get(msg.id)
      if (wait) { waits.delete(msg.id); wait(msg) }
    }
  })

  return {
    call(name, args = {}) {
      return new Promise((resolve, reject) => {
        const mid = ++id
        waits.set(mid, (msg) => msg.error ? reject(new Error(msg.error.message)) : resolve(parseResult(msg.result)))
        child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: mid, method: 'tools/call', params: { name, arguments: args } }) + '\n')
      })
    },
  }
}

async function startHttp(t) {
  const server = http.createServer((req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<!doctype html><html><body>ok</body></html>')
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  t.after(() => new Promise((resolve) => server.close(resolve)))
  return server.address().port
}

test('并发两次 launch 得到两个实例、同一进程端口，close 一个后另一个仍可用', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const [a, b] = await Promise.all([srv.call('browser_launch', {}), srv.call('browser_launch', {})])
  assert.ok(a.instanceId && b.instanceId && a.instanceId !== b.instanceId)
  assert.equal(a.port, b.port)
  await srv.call('browser_close', { instanceId: a.instanceId })
  const r = await srv.call('browser_eval', { instanceId: b.instanceId, expression: '1+1' })
  assert.equal(r, 2)
  await srv.call('browser_close', { all: true })
})

test('不同实例的 cookie 与 localStorage 互不可见', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t)
  const a = await srv.call('browser_launch', {})
  const b = await srv.call('browser_launch', {})
  const url = `http://127.0.0.1:${httpPort}/`
  await srv.call('browser_navigate', { instanceId: a.instanceId, url })
  await srv.call('browser_navigate', { instanceId: b.instanceId, url })
  await srv.call('browser_eval', {
    instanceId: a.instanceId,
    expression: "localStorage.setItem('k','A'); document.cookie='c=A'",
  })
  assert.equal(await srv.call('browser_eval', { instanceId: b.instanceId, expression: "localStorage.getItem('k')" }), null)
  assert.equal(await srv.call('browser_eval', { instanceId: b.instanceId, expression: 'document.cookie' }), '')
  await srv.call('browser_close', { all: true })
})

test('A 等待期间 B 的操作不被阻塞', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const a = await srv.call('browser_launch', {})
  const b = await srv.call('browser_launch', {})
  const slow = srv.call('browser_wait_for', { instanceId: a.instanceId, text: '不会出现的文字', timeoutMs: 3000 })
  const t0 = Date.now()
  await srv.call('browser_eval', { instanceId: b.instanceId, expression: '1+1' })
  assert.ok(Date.now() - t0 < 1500, `B 被阻塞 ${Date.now() - t0}ms`)
  await slow
  await srv.call('browser_close', { all: true })
})

test('关闭实例立即取消在途等待', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const a = await srv.call('browser_launch', {})
  const slow = srv.call('browser_wait_for', { instanceId: a.instanceId, text: '不会出现的文字', timeoutMs: 10000 })
  await new Promise((r) => setTimeout(r, 300))
  const t0 = Date.now()
  await srv.call('browser_close', { instanceId: a.instanceId })
  await assert.rejects(slow, /实例已关闭/)
  assert.ok(Date.now() - t0 < 1500, `取消耗时 ${Date.now() - t0}ms`)
})

test('单实例不传 instanceId 可正常调用，多实例不传则报错', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  await srv.call('browser_launch', {})
  assert.equal(await srv.call('browser_eval', { expression: '1+1' }), 2)
  const b = await srv.call('browser_launch', {})
  await assert.rejects(srv.call('browser_eval', { expression: '1+1' }), /存在多个实例，请传 instanceId/)
  await srv.call('browser_close', { instanceId: b.instanceId })
})

test('启动中途再次 launch 不会失败', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const first = srv.call('browser_launch', {})
  await new Promise((r) => setTimeout(r, 120))
  const second = srv.call('browser_launch', {})
  const [a, b] = await Promise.all([first, second])
  assert.ok(a.instanceId && b.instanceId && a.instanceId !== b.instanceId)
  assert.equal(a.port, b.port)
  await srv.call('browser_close', { all: true })
})

test('Chromium 进程被杀后可以重新 launch', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const a = await srv.call('browser_launch', {})
  const pid = Number(execFileSync('pgrep', ['-f', `remote-debugging-port=${a.port}`]).toString().trim().split('\n')[0])
  process.kill(pid, 'SIGKILL')
  await new Promise((r) => setTimeout(r, 500))
  const b = await srv.call('browser_launch', {})
  assert.ok(b.instanceId)
  await srv.call('browser_close', { all: true })
})

test('close all 会取消在途等待', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const a = await srv.call('browser_launch', {})
  const slow = srv.call('browser_wait_for', { instanceId: a.instanceId, text: '不会出现的文字', timeoutMs: 10000 })
  await new Promise((r) => setTimeout(r, 300))
  const t0 = Date.now()
  await srv.call('browser_close', { all: true })
  await assert.rejects(slow, /实例已关闭/)
  assert.ok(Date.now() - t0 < 1500, `取消耗时 ${Date.now() - t0}ms`)
})

test('保存的登录态可载入另一实例，原实例不受影响', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t)
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'browser-storage-')), 'login.json')
  const url = `http://127.0.0.1:${httpPort}/`
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url })
  await srv.call('browser_eval', {
    instanceId: a.instanceId,
    expression: "localStorage.setItem('k','A'); document.cookie='c=A'",
  })
  await srv.call('browser_save_storage', { instanceId: a.instanceId, path: file })
  const b = await srv.call('browser_launch', {})
  await srv.call('browser_load_storage', { instanceId: b.instanceId, path: file })
  assert.equal(await srv.call('browser_eval', { instanceId: b.instanceId, expression: "localStorage.getItem('k')" }), 'A')
  assert.match(await srv.call('browser_eval', { instanceId: b.instanceId, expression: 'document.cookie' }), /c=A/)
  assert.equal(await srv.call('browser_eval', { instanceId: a.instanceId, expression: "localStorage.getItem('k')" }), 'A')
  await srv.call('browser_close', { all: true })
})

test('不能 attach 到其他实例的页面', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const a = await srv.call('browser_launch', {})
  const b = await srv.call('browser_launch', {})
  const targets = await srv.call('browser_target', { instanceId: a.instanceId, action: 'list' })
  await assert.rejects(
    srv.call('browser_target', { instanceId: b.instanceId, action: 'attach', targetId: targets[0].targetId }),
    /不是本实例的页面/,
  )
  await srv.call('browser_close', { all: true })
})

test('每个实例使用自己的视口尺寸', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const a = await srv.call('browser_launch', { width: 800, height: 600 })
  const b = await srv.call('browser_launch', { width: 1200, height: 700 })
  assert.deepEqual(await srv.call('browser_eval', { instanceId: a.instanceId, expression: '[innerWidth, innerHeight]' }), [800, 600])
  assert.deepEqual(await srv.call('browser_eval', { instanceId: b.instanceId, expression: '[innerWidth, innerHeight]' }), [1200, 700])
  await srv.call('browser_close', { all: true })
})

test('close all 后 Chromium 调试端口关闭', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_close', { all: true })
  const deadline = Date.now() + 2000
  let alive = true
  while (Date.now() < deadline) {
    try {
      await fetch(`http://127.0.0.1:${a.port}/json/version`, { signal: AbortSignal.timeout(500) })
    } catch {
      alive = false
      break
    }
    await new Promise((r) => setTimeout(r, 100))
  }
  assert.equal(alive, false, '进程未退出')
})
