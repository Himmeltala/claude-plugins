/*
 * @Author: Himmeltala
 * @Date: 2026-12-02 22:42:28
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\tests\browser-instances.test.mjs
 * @Description: 浏览器实例并发与关闭的单元测试
 */

import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import fs from 'node:fs'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const SERVER = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../mcp/browser-server.mjs')
const CHROMIUM = process.env.CHROMIUM_BIN || [
  '/usr/bin/chromium',
  '/usr/bin/chromium-browser',
  '/usr/bin/google-chrome-stable',
  '/usr/bin/google-chrome',
  '/opt/google/chrome/chrome',
].find((candidate) => fs.existsSync(candidate)) || '/usr/bin/chromium'
const hasChromium = fs.existsSync(CHROMIUM)

function parseResult(result) {
  const text = result?.content?.[0]?.text
  if (text === undefined) return result
  try { return JSON.parse(text) } catch { return text }
}

async function startServer(t, extraEnv = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-mcp-test-'))
  const port = 9500 + (process.pid % 400)
  const child = spawn(process.execPath, [SERVER], {
    env: {
      ...process.env,
      CHROMIUM_BIN: CHROMIUM,
      BROWSER_PROFILE: path.join(dir, 'profile'),
      BROWSER_PORT: String(port),
      ...extraEnv,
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
        waits.set(mid, (msg) => {
          if (msg.error) return reject(new Error(msg.error.message))
          // 规范：工具执行错误是 isError=true 的结果，客户端按失败处理
          if (msg.result?.isError) return reject(new Error(msg.result.content?.[0]?.text || '工具执行失败'))
          resolve(parseResult(msg.result))
        })
        child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: mid, method: 'tools/call', params: { name, arguments: args } }) + '\n')
      })
    },
  }
}

async function startHttp(t, handler) {
  const server = http.createServer(handler || ((req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<!doctype html><html><body>ok</body></html>')
  }))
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

test('browser_image_text 调用 tesseract 并返回文本', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-ocr-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const img = path.join(dir, 'a b.png')
  const argvFile = path.join(dir, 'argv.txt')
  fs.writeFileSync(img, 'not-a-real-image')
  const fake = path.join(dir, 'tesseract.sh')
  fs.writeFileSync(fake, `#!/bin/sh\nprintf '%s\\n' "$@" > '${argvFile}'\nprintf 'FAKE OCR 文本'\n`, { mode: 0o755 })
  const srv = await startServer(t, { TESSERACT_BIN: fake })
  const r = await srv.call('browser_image_text', { path: img })
  assert.equal(r.ok, true)
  assert.equal(r.text, 'FAKE OCR 文本')
  assert.equal(r.path, img)
  assert.equal(r.lang, 'chi_sim+eng')
  assert.equal(r.chars, 11)
  assert.deepEqual(fs.readFileSync(argvFile, 'utf8').trim().split('\n'), [img, 'stdout', '-l', 'chi_sim+eng'])
})

test('browser_image_text 透传 psm 与 lang', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-ocr-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const img = path.join(dir, 'b.png')
  const argvFile = path.join(dir, 'argv.txt')
  fs.writeFileSync(img, 'x')
  const fake = path.join(dir, 'tesseract.sh')
  fs.writeFileSync(fake, `#!/bin/sh\nprintf '%s\\n' "$@" > '${argvFile}'\nprintf 'ok'\n`, { mode: 0o755 })
  const srv = await startServer(t, { TESSERACT_BIN: fake })
  await srv.call('browser_image_text', { path: img, lang: 'eng', psm: 6 })
  assert.deepEqual(fs.readFileSync(argvFile, 'utf8').trim().split('\n'), [img, 'stdout', '-l', 'eng', '--psm', '6'])
})

test('图片不存在时报错', async (t) => {
  const srv = await startServer(t)
  await assert.rejects(srv.call('browser_image_text', { path: '/no/such/image.png' }), /图片不存在：\/no\/such\/image\.png/)
})

test('缺少 tesseract 时给出安装命令', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-ocr-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const img = path.join(dir, 'a.bin')
  fs.writeFileSync(img, 'x')
  const srv = await startServer(t, { TESSERACT_BIN: '/no/such/tesseract' })
  await assert.rejects(srv.call('browser_image_text', { path: img }), /未安装 tesseract，先运行 sudo apt install/)
})

test('图片没有文字时返回空文本', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-ocr-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const img = path.join(dir, 'blank.bin')
  fs.writeFileSync(img, 'x')
  const fake = path.join(dir, 'tesseract-empty.sh')
  fs.writeFileSync(fake, '#!/bin/sh\nexit 0\n', { mode: 0o755 })
  const srv = await startServer(t, { TESSERACT_BIN: fake })
  const r = await srv.call('browser_image_text', { path: img })
  assert.equal(r.ok, true)
  assert.equal(r.text, '')
})

test('tesseract 报错时透出 stderr', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-ocr-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const img = path.join(dir, 'lang.bin')
  fs.writeFileSync(img, 'x')
  const fake = path.join(dir, 'tesseract-fail.sh')
  fs.writeFileSync(fake, "#!/bin/sh\necho 'Error opening data file chi_sim.traineddata' >&2\nexit 1\n", { mode: 0o755 })
  const srv = await startServer(t, { TESSERACT_BIN: fake })
  await assert.rejects(srv.call('browser_image_text', { path: img }), /Error opening data file chi_sim\.traineddata/)
})

test('多实例时 OCR 调用不需要 instanceId', { skip: !hasChromium }, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-ocr-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const img = path.join(dir, 'a.bin')
  fs.writeFileSync(img, 'x')
  const fake = path.join(dir, 'tesseract.sh')
  fs.writeFileSync(fake, "#!/bin/sh\nprintf 'OCR OK'\n", { mode: 0o755 })
  const srv = await startServer(t, { TESSERACT_BIN: fake })
  await srv.call('browser_launch', {})
  await srv.call('browser_launch', {})
  const r = await srv.call('browser_image_text', { path: img })
  assert.equal(r.text, 'OCR OK')
  await srv.call('browser_close', { all: true })
})

test('真实截图能被识别出文字', { skip: !hasChromium || !fs.existsSync('/usr/bin/tesseract') }, async (t) => {
  const srv = await startServer(t, { TESSERACT_BIN: '/usr/bin/tesseract' })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: 'data:text/html,<h1>HELLO OCR 123</h1>' })
  const img = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'browser-ocr-')), 'shot.png')
  await srv.call('browser_screenshot', { instanceId: a.instanceId, path: img })
  const r = await srv.call('browser_image_text', { path: img, lang: 'eng' })
  assert.match(r.text, /HELLO/)
  assert.match(r.text, /123/)
  await srv.call('browser_close', { all: true })
})

test('browser_console 能读到 console.error 与未捕获异常', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end("<script>console.error('boom-console');setTimeout(()=>{throw new Error('boom-async')},0)</script>")
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await new Promise((r) => setTimeout(r, 500))
  const r = await srv.call('browser_console', { instanceId: a.instanceId })
  assert.ok(r.entries.some((e) => e.text.includes('boom-console')))
  assert.ok(r.entries.some((e) => e.text.includes('boom-async')))
  await srv.call('browser_close', { all: true })
})

test('弹窗默认接受并记录，可切换为拒绝', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<button onclick="confirm(\'sure?\')">ask</button>')
  })
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await srv.call('browser_click', { instanceId, text: 'ask' })
  await new Promise((r) => setTimeout(r, 300))
  let r = await srv.call('browser_dialog', { instanceId, action: 'list' })
  assert.equal(r.dialogs.at(-1).accepted, true)
  await srv.call('browser_dialog', { instanceId, action: 'dismiss' })
  await srv.call('browser_click', { instanceId, text: 'ask' })
  await new Promise((r) => setTimeout(r, 300))
  r = await srv.call('browser_dialog', { instanceId, action: 'list' })
  assert.equal(r.dialogs.at(-1).accepted, false)
  await srv.call('browser_close', { all: true })
})

test('点击后能等待并取得下载文件', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    if (req.url === '/file') {
      res.setHeader('content-disposition', 'attachment; filename="report.txt"')
      res.end('downloaded-content')
      return
    }
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<a href="/file">下载</a>')
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await srv.call('browser_click', { instanceId: a.instanceId, text: '下载' })
  const d = await srv.call('browser_wait_download', { instanceId: a.instanceId, filename: 'report.txt' })
  assert.ok(d.path)
  assert.equal(fs.readFileSync(d.path, 'utf8'), 'downloaded-content')
  await srv.call('browser_close', { all: true })
})

test('等待下载时不阻塞同实例其他工具', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const a = await srv.call('browser_launch', {})
  const slow = srv.call('browser_wait_download', { instanceId: a.instanceId, timeoutMs: 3000 })
  await new Promise((r) => setTimeout(r, 300))
  const t0 = Date.now()
  await srv.call('browser_eval', { instanceId: a.instanceId, expression: '1+1' })
  assert.ok(Date.now() - t0 < 1500, `被阻塞 ${Date.now() - t0}ms`)
  await assert.rejects(slow, /等待下载超时/)
  await srv.call('browser_close', { all: true })
})

test('能列出并操作同源 iframe', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<iframe name="inner" srcdoc="<button id=b onclick=&quot;this.textContent=\'clicked\'&quot;>内部按钮</button>"></iframe>')
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await new Promise((r) => setTimeout(r, 500))
  const frames = await srv.call('browser_frame', { instanceId: a.instanceId, action: 'list' })
  const inner = frames.frames.find((f) => f.name === 'inner')
  assert.equal(inner.kind, 'same')
  await srv.call('browser_frame', { instanceId: a.instanceId, action: 'attach', frameId: inner.frameId })
  assert.match(await srv.call('browser_text', { instanceId: a.instanceId }), /内部按钮/)
  await srv.call('browser_click', { instanceId: a.instanceId, text: '内部按钮' })
  assert.match(await srv.call('browser_text', { instanceId: a.instanceId }), /clicked/)
  await srv.call('browser_frame', { instanceId: a.instanceId, action: 'main' })
  await srv.call('browser_close', { all: true })
})

test('能列出并读取跨站 iframe', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const innerPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<p>cross-frame</p><button onclick="this.textContent=\'cross-clicked\'">跨站按钮</button>')
  })
  const outerPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end(`<iframe src="http://localhost:${innerPort}/"></iframe>`)
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${outerPort}/` })
  await new Promise((r) => setTimeout(r, 800))
  const frames = await srv.call('browser_frame', { instanceId: a.instanceId, action: 'list' })
  const cross = frames.frames.find((f) => f.kind === 'oopif')
  assert.ok(cross, '没有跨站 iframe 条目')
  await srv.call('browser_frame', { instanceId: a.instanceId, action: 'attach', frameId: cross.frameId })
  assert.match(await srv.call('browser_text', { instanceId: a.instanceId }), /cross-frame/)
  await srv.call('browser_click', { instanceId: a.instanceId, text: '跨站按钮' })
  assert.match(await srv.call('browser_text', { instanceId: a.instanceId }), /cross-clicked/)
  await srv.call('browser_close', { all: true })
})

test('iframe 内导航后活动 frame 自动回主页面', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    if (req.url === '/other') { res.end('<p>moved</p>'); return }
    res.end('<iframe name="inner" srcdoc="<a href=&quot;/other&quot;>go</a>"></iframe>')
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await new Promise((r) => setTimeout(r, 500))
  const frames = await srv.call('browser_frame', { instanceId: a.instanceId, action: 'list' })
  const inner = frames.frames.find((f) => f.name === 'inner')
  await srv.call('browser_frame', { instanceId: a.instanceId, action: 'attach', frameId: inner.frameId })
  await srv.call('browser_click', { instanceId: a.instanceId, text: 'go' })
  await new Promise((r) => setTimeout(r, 800))
  const onMain = await srv.call('browser_eval', { instanceId: a.instanceId, expression: '!!document.querySelector("iframe")' })
  assert.equal(onMain, true)
  await srv.call('browser_close', { all: true })
})

test('跨站 iframe 反复进入退出不重复采集控制台', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const innerPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<p>cross</p>')
  })
  const outerPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end(`<iframe src="http://localhost:${innerPort}/"></iframe>`)
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${outerPort}/` })
  await new Promise((r) => setTimeout(r, 800))
  let frames = await srv.call('browser_frame', { instanceId: a.instanceId, action: 'list' })
  const cross = frames.frames.find((f) => f.kind === 'oopif')
  await srv.call('browser_frame', { instanceId: a.instanceId, action: 'attach', frameId: cross.frameId })
  await srv.call('browser_frame', { instanceId: a.instanceId, action: 'main' })
  await srv.call('browser_frame', { instanceId: a.instanceId, action: 'attach', frameId: cross.frameId })
  await srv.call('browser_eval', { instanceId: a.instanceId, expression: "console.log('dup-check')" })
  await new Promise((r) => setTimeout(r, 500))
  const r = await srv.call('browser_console', { instanceId: a.instanceId })
  assert.equal(r.entries.filter((e) => e.text.includes('dup-check')).length, 1)
  await srv.call('browser_close', { all: true })
})

test('多实例时未 attach 的跨站 iframe 下载仍归到正确实例', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const innerPort = await startHttp(t, (req, res) => {
    if (req.url === '/file') {
      res.setHeader('content-disposition', 'attachment; filename="iframe-report.txt"')
      res.end('iframe-download')
      return
    }
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<a id=d href="/file" download="iframe-report.txt">dl</a><script>d.click()</script>')
  })
  const outerPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end(`<iframe src="http://localhost:${innerPort}/"></iframe>`)
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${outerPort}/` })
  const d = await srv.call('browser_wait_download', { instanceId: a.instanceId, filename: 'iframe-report.txt', timeoutMs: 8000 })
  assert.equal(fs.readFileSync(d.path, 'utf8'), 'iframe-download')
  await srv.call('browser_close', { all: true })
})

test('页面自行弹出的 confirm 也被自动接受', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end("<script>setTimeout(()=>confirm('auto-dialog'),100)</script>")
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await new Promise((r) => setTimeout(r, 800))
  const r = await srv.call('browser_dialog', { instanceId: a.instanceId, action: 'list' })
  assert.ok(r.dialogs.some((d) => d.message === 'auto-dialog' && d.accepted === true))
  assert.equal(await srv.call('browser_eval', { instanceId: a.instanceId, expression: '1+1' }), 2)
  await srv.call('browser_close', { all: true })
})

test('browser_console 支持 limit 与 clear', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const a = await srv.call('browser_launch', {})
  for (let i = 0; i < 5; i++) {
    await srv.call('browser_eval', { instanceId: a.instanceId, expression: `console.log('line-${i}')` })
  }
  await new Promise((r) => setTimeout(r, 300))
  const limited = await srv.call('browser_console', { instanceId: a.instanceId, limit: 2 })
  assert.equal(limited.entries.length, 2)
  const cleared = await srv.call('browser_console', { instanceId: a.instanceId, action: 'clear' })
  assert.equal(cleared.cleared, true)
  assert.equal((await srv.call('browser_console', { instanceId: a.instanceId })).total, 0)
  await srv.call('browser_close', { all: true })
})

test('等待元素可见、隐藏与文字消失', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<div id=box>框</div><div id=gone>会消失</div><script>setTimeout(()=>{document.getElementById(\'gone\').remove()},300)</script>')
  })
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  assert.equal((await srv.call('browser_wait_for', { instanceId, selector: '#box', state: 'visible', timeoutMs: 2000 })).ok, true)
  const t0 = Date.now()
  assert.equal((await srv.call('browser_wait_for', { instanceId, selector: '#nope', state: 'hidden', timeoutMs: 2000 })).ok, true)
  assert.ok(Date.now() - t0 < 500, `hidden 等待了 ${Date.now() - t0}ms`)
  assert.equal((await srv.call('browser_wait_for', { instanceId, textGone: '会消失', timeoutMs: 3000 })).ok, true)
  await srv.call('browser_close', { all: true })
})

test('hover 触发事件，按键能送达', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<button onmouseenter="this.textContent=\'hovered\'">hover 目标</button><input id=k><script>document.getElementById(\'k\').addEventListener(\'keydown\',e=>{document.title=\'key-\'+e.key})</script>')
  })
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await srv.call('browser_hover', { instanceId, text: 'hover 目标' })
  assert.match(await srv.call('browser_text', { instanceId, selector: 'button' }), /hovered/)
  await srv.call('browser_key', { instanceId, key: 'a', selector: '#k' })
  assert.equal(await srv.call('browser_eval', { instanceId, expression: 'document.title' }), 'key-a')
  await srv.call('browser_key', { instanceId, key: 'Shift+a', selector: '#k' })
  assert.equal(await srv.call('browser_eval', { instanceId, expression: 'document.title' }), 'key-A')
  await srv.call('browser_close', { all: true })
})

test('cookie 可以写入、读取、删除与清空', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t)
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  const url = `http://127.0.0.1:${httpPort}/`
  await srv.call('browser_navigate', { instanceId, url })
  await srv.call('browser_cookie', { instanceId, action: 'set', name: 'sid', value: 'abc', url, httpOnly: true })
  assert.doesNotMatch(await srv.call('browser_eval', { instanceId, expression: 'document.cookie' }), /sid=abc/)
  assert.equal((await srv.call('browser_cookie', { instanceId, action: 'list', name: 'sid' })).cookies.length, 1)
  await srv.call('browser_cookie', { instanceId, action: 'delete', name: 'sid' })
  assert.equal((await srv.call('browser_cookie', { instanceId, action: 'list', name: 'sid' })).cookies.length, 0)
  await srv.call('browser_cookie', { instanceId, action: 'clear' })
  await srv.call('browser_close', { all: true })
})

test('按元素截图并导出 PDF', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<div style="height:800px"></div><div id=card style="width:200px;height:80px;background:#ddd">卡片</div><div style="height:1200px"></div>')
  })
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-shot-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  const shot = await srv.call('browser_screenshot_element', { instanceId, selector: '#card', path: path.join(dir, 'card.png') })
  assert.ok(fs.statSync(shot.path).size > 0)
  assert.ok(shot.rect.width >= 200)
  assert.ok(shot.rect.y > 700, `元素截图未计入滚动偏移：y=${shot.rect.y}`)
  const pdf = await srv.call('browser_pdf', { instanceId, path: path.join(dir, 'page.pdf') })
  const pdfBuf = fs.readFileSync(pdf.path)
  assert.equal(pdfBuf.subarray(0, 4).toString(), '%PDF')
  assert.match(pdfBuf.toString('latin1'), /\/MediaBox\s*\[\s*0\s+0\s+595/)
  await srv.call('browser_close', { all: true })
})

test('browser_type 支持 contenteditable，clear 会替换原文本', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end(`<div id="ed" contenteditable="true" style="min-height:24px;border:1px solid #ccc"></div><p id="out"></p>
      <script>ed.addEventListener('input',()=>{out.textContent=ed.innerText})</script>`)
  })
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await srv.call('browser_type', { instanceId, selector: '#ed', text: '你好 abc' })
  const first = await srv.call('browser_eval', { instanceId, expression: "document.querySelector('#ed').innerText.trim()" })
  assert.equal(first, '你好 abc')
  await srv.call('browser_type', { instanceId, selector: '#ed', text: '替换' })
  const second = await srv.call('browser_eval', { instanceId, expression: "document.querySelector('#ed').innerText.trim()" })
  assert.equal(second, '替换')
  const echoed = await srv.call('browser_eval', { instanceId, expression: "document.querySelector('#out').textContent" })
  assert.equal(echoed, '替换')
  await srv.call('browser_close', { all: true })
})

test('按文字点击优先命中最小的可见元素', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end(`<div id="wrap">上面一大段说明文字，下面是目标<span id="hit">🌈想吃嘎嘎</span>后面还有很多无关文字</div><p id="out"></p>
      <script>
        wrap.onclick=()=>{out.textContent='outer'};
        hit.onclick=(e)=>{e.stopPropagation();out.textContent='inner'};
      </script>`)
  })
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  const click = await srv.call('browser_click', { instanceId, text: '想吃嘎嘎' })
  assert.equal(click.ok, true)
  assert.equal(click.matched.tag, 'SPAN')
  assert.equal(await srv.call('browser_eval', { instanceId, expression: "document.querySelector('#out').textContent" }), 'inner')
  await srv.call('browser_close', { all: true })
})

test('browser_save_image 按原图尺寸保存 data URL', { skip: !hasChromium }, async (t) => {
  const png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end(`<img id="q" width="20" height="20" src="data:image/png;base64,${png}">`)
  })
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-image-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  const saved = await srv.call('browser_save_image', { instanceId, selector: '#q', path: path.join(dir, 'q.png') })
  assert.deepEqual(fs.readFileSync(saved.path), Buffer.from(png, 'base64'))
  assert.equal(saved.width, 1)
  assert.equal(saved.height, 1)
  await srv.call('browser_close', { all: true })
})

test('元素截图支持 scale 放大输出', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<div id="card" style="width:200px;height:80px;background:#ddd">卡片</div>')
  })
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-scale-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  const shot = await srv.call('browser_screenshot_element', { instanceId, selector: '#card', path: path.join(dir, 'card.png'), scale: 2 })
  const buf = fs.readFileSync(shot.path)
  assert.equal(buf.readUInt32BE(16), 400)
  assert.equal(buf.readUInt32BE(20), 160)
  await srv.call('browser_close', { all: true })
})

test('能等待接口响应并记录 500 到控制台', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    if (req.url === '/api/fail') { res.statusCode = 500; res.end('bad'); return }
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end("<script>fetch('/api/fail')</script>")
  })
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  const r = await srv.call('browser_wait_for_response', { instanceId, urlContains: '/api/fail', status: 500, timeoutMs: 5000 })
  assert.equal(r.status, 500)
  const console = await srv.call('browser_console', { instanceId })
  assert.ok(console.entries.some((e) => e.type === 'http' && e.text.includes('500')))
  await srv.call('browser_close', { all: true })
})

test('iframe 内 hover 退化为 JS 事件', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<iframe name="inner" srcdoc="<button onmouseover=&quot;this.textContent=\'js-hovered\'&quot;>iframe hover</button>"></iframe>')
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await new Promise((r) => setTimeout(r, 500))
  const frames = await srv.call('browser_frame', { instanceId: a.instanceId, action: 'list' })
  const inner = frames.frames.find((f) => f.name === 'inner')
  await srv.call('browser_frame', { instanceId: a.instanceId, action: 'attach', frameId: inner.frameId })
  await srv.call('browser_hover', { instanceId: a.instanceId, text: 'iframe hover' })
  assert.match(await srv.call('browser_text', { instanceId: a.instanceId }), /js-hovered/)
  await srv.call('browser_close', { all: true })
})

test('iframe 被移除后活动 frame 回到主页面', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<iframe name="inner" srcdoc="<p>临时</p>"></iframe><script>window.removeFrame=()=>document.querySelector(\'iframe\').remove()</script>')
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await new Promise((r) => setTimeout(r, 500))
  const frames = await srv.call('browser_frame', { instanceId: a.instanceId, action: 'list' })
  const inner = frames.frames.find((f) => f.name === 'inner')
  await srv.call('browser_frame', { instanceId: a.instanceId, action: 'attach', frameId: inner.frameId })
  // 移除 iframe 会把执行它的上下文一起销毁，调用本身可能报错，只验证后续状态。
  await srv.call('browser_eval', { instanceId: a.instanceId, expression: 'parent.removeFrame()' }).catch(() => {})
  await new Promise((r) => setTimeout(r, 500))
  assert.equal(await srv.call('browser_eval', { instanceId: a.instanceId, expression: '1+1' }), 2)
  await srv.call('browser_close', { all: true })
})

test('Chromium 缺失时启动立即报错并给出设置提示', async (t) => {
  const srv = await startServer(t, { CHROMIUM_BIN: '/no/such/chromium' })
  const t0 = Date.now()
  await assert.rejects(srv.call('browser_launch', {}), /Chromium 不存在：\/no\/such\/chromium/)
  assert.ok(Date.now() - t0 < 3000, `失败耗时 ${Date.now() - t0}ms`)
})

test('deep 能操作 Shadow DOM 内元素', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end(`<div id="host"></div><script>
      const root = document.getElementById('host').attachShadow({ mode: 'open' });
      root.innerHTML = '<button id="in" onclick="this.textContent=\\'deep-clicked\\'">shadow 按钮</button><input id="si">';
    </script>`)
  })
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  assert.equal((await srv.call('browser_wait_for', { instanceId, selector: '#in', state: 'visible', deep: true, timeoutMs: 2000 })).ok, true)
  await srv.call('browser_click', { instanceId, text: 'shadow 按钮', deep: true })
  assert.match(await srv.call('browser_text', { instanceId, selector: '#in', deep: true }), /deep-clicked/)
  await srv.call('browser_type', { instanceId, selector: '#si', text: 'abc', deep: true })
  assert.equal(await srv.call('browser_eval', { instanceId, expression: "document.getElementById('host').shadowRoot.querySelector('#si').value" }), 'abc')
  await srv.call('browser_close', { all: true })
})

test('target=_blank 点击能开新页签并读取', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    if (req.url === '/next') { res.end('<p>tab-two</p>'); return }
    res.end('<a href="/next" target="_blank">外部链接</a>')
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await srv.call('browser_click', { instanceId: a.instanceId, selector: 'a' })
  await new Promise((r) => setTimeout(r, 1500))
  const targets = await srv.call('browser_target', { action: 'list' })
  const next = targets.find((x) => x.url.includes('/next'))
  assert.ok(next, '没有新页签')
  await srv.call('browser_target', { action: 'attach', targetId: next.targetId })
  assert.match(await srv.call('browser_eval', { instanceId: a.instanceId, expression: 'document.body.innerText' }), /tab-two/)
  await srv.call('browser_close', { all: true })
})

test('browser_new_page 新建并切换', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<p>新页签</p>')
  })
  const a = await srv.call('browser_launch', {})
  const page = await srv.call('browser_new_page', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/new` })
  assert.ok(page.targetId)
  assert.match(await srv.call('browser_eval', { instanceId: a.instanceId, expression: 'document.body.innerText' }), /新页签/)
  const targets = await srv.call('browser_target', { action: 'list' })
  assert.ok(targets.length >= 2)
  await srv.call('browser_close', { all: true })
})

test('点击返回命中详情，支持 index、expect 与自动切新页签', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    if (req.url === '/one') { res.end('<p>page-one</p>'); return }
    if (req.url === '/two') { res.end('<p>page-two</p>'); return }
    res.end('<a href="/one" target="_blank">链接一</a><a href="/two" target="_blank">链接二</a><button onclick="this.textContent=\'已点击\'">按钮</button>')
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  const btn = await srv.call('browser_click', { instanceId: a.instanceId, text: '按钮', expectText: '已点击', expectTimeoutMs: 2000 })
  assert.equal(btn.expectFound, true)
  assert.equal(btn.matches, 1)
  assert.equal(btn.matched.tag, 'BUTTON')
  const link = await srv.call('browser_click', { instanceId: a.instanceId, selector: 'a', index: 1, switchNewTab: true })
  assert.equal(link.matches, 2)
  assert.match(link.matched.href, /\/two$/)
  assert.equal(link.switched, true)
  assert.match(await srv.call('browser_eval', { instanceId: a.instanceId, expression: 'document.body.innerText' }), /page-two/)
  await srv.call('browser_close', { all: true })
})

test('页签可关闭、关闭当前自动切换、closeOthers 与 attach latest', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end(`<p>${req.url}</p>`)
  })
  const a = await srv.call('browser_launch', {})
  await srv.call('browser_new_page', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/p1` })
  await srv.call('browser_new_page', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/p2` })
  const latest = await srv.call('browser_target', { instanceId: a.instanceId, action: 'attach', latest: true })
  assert.match(latest.url, /\/p1$/)
  const closed = await srv.call('browser_target', { instanceId: a.instanceId, action: 'close' })
  assert.ok(closed.switchedTo)
  assert.match(await srv.call('browser_eval', { instanceId: a.instanceId, expression: 'location.pathname' }), /p2/)

  await srv.call('browser_new_page', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/p3` })
  const others = await srv.call('browser_target', { instanceId: a.instanceId, action: 'closeOthers' })
  assert.ok(others.closed.length >= 1)
  const targets = await srv.call('browser_target', { instanceId: a.instanceId, action: 'list' })
  assert.equal(targets.length, 1)
  await srv.call('browser_close', { all: true })
})

test('登录态可保存并在新实例载入，browser_info 可查环境', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end('<p>storage-page</p>')
  })
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-login-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const storagePath = path.join(dir, 'login.json')

  const info = await srv.call('browser_info', {})
  assert.ok(info.version)
  assert.equal(info.chromiumExists, true)

  const a = await srv.call('browser_launch', {})
  await srv.call('browser_navigate', { instanceId: a.instanceId, url: `http://127.0.0.1:${httpPort}/` })
  await srv.call('browser_eval', { instanceId: a.instanceId, expression: "localStorage.setItem('k','persist'); document.cookie='c=1;path=/' " })
  await srv.call('browser_close', { instanceId: a.instanceId, saveStorage: storagePath })
  assert.ok(fs.existsSync(storagePath))

  const b = await srv.call('browser_launch', { storage: storagePath })
  assert.equal(b.storage?.ok, true)
  assert.equal(await srv.call('browser_eval', { instanceId: b.instanceId, expression: "localStorage.getItem('k')" }), 'persist')
  assert.match(await srv.call('browser_eval', { instanceId: b.instanceId, expression: 'document.cookie' }), /c=1/)
  await srv.call('browser_close', { all: true })
})

test('Shadow DOM 等待、查找、文本截断与元素 OCR', { skip: !hasChromium }, async (t) => {
  const srv = await startServer(t)
  const httpPort = await startHttp(t, (req, res) => {
    res.setHeader('content-type', 'text/html; charset=utf-8')
    res.end(`<div id="host"></div><script>
      const root = document.getElementById('host').attachShadow({ mode: 'open' });
      root.innerHTML = '<div id="t">shadow 文本</div><button style="font-size:40px;padding:12px 24px">OCR BTN</button>';
    </script>`)
  })
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-ocr-el-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const a = await srv.call('browser_launch', {})
  const { instanceId } = a
  await srv.call('browser_navigate', { instanceId, url: `http://127.0.0.1:${httpPort}/` })
  assert.equal((await srv.call('browser_wait_for', { instanceId, text: 'shadow 文本', deep: true, timeoutMs: 2000 })).ok, true)
  const found = await srv.call('browser_find', { instanceId, selector: 'button', deep: true })
  assert.equal(found.total, 1)
  assert.match(found.elements[0].text, /OCR BTN/)

  await srv.call('browser_eval', { instanceId, expression: "const p=document.createElement('pre'); p.textContent='x'.repeat(30000); document.body.appendChild(p); 'ok'" })
  const long = await srv.call('browser_text', { instanceId, maxChars: 100 })
  assert.match(long, /已截断：共 30000 字符/)

  const ocr = await srv.call('browser_ocr', { instanceId, selector: 'button', deep: true, lang: 'eng', psm: 6, path: path.join(dir, 'btn.png') })
  assert.match(ocr.text, /OCR/)
  assert.ok(fs.statSync(ocr.path).size > 0)
  await srv.call('browser_close', { all: true })
})
