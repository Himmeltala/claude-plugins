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

const CHROMIUM = process.env.CHROMIUM_BIN || '/usr/bin/chromium'
const PROFILE = process.env.BROWSER_PROFILE || '/tmp/claude-browser-profile'
const DEBUG_PORT = Number(process.env.BROWSER_PORT || 9444)
const PROBE_HOSTS = ['127.0.0.1', '[::1]']
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

let proc = null
let ws = null
let sessionId = null
let seq = 0
const pending = new Map()

async function connectWs(url) {
  ws = new WebSocket(url)
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej })
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id && pending.has(msg.id)) {
      const { res, rej } = pending.get(msg.id)
      pending.delete(msg.id)
      msg.error ? rej(new Error(JSON.stringify(msg.error))) : res(msg.result)
    }
  }
}

function send(method, params = {}, sid = sessionId) {
  const id = ++seq
  return new Promise((res, rej) => {
    pending.set(id, { res, rej })
    ws.send(JSON.stringify({ id, method, params, ...(sid ? { sessionId: sid } : {}) }))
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

// 从 start 起找第一个 IPv4/IPv6 都空闲的端口；端口被其他会话的 Chromium 占用时不再硬撞。
async function pickFreePort(start, maxTries = 200) {
  for (let port = start; port < start + maxTries; port++) {
    let free = true
    for (const host of PROBE_HOSTS) {
      if (!(await isPortFree(port, host === '[::1]' ? '::1' : host))) { free = false; break }
    }
    if (free) return port
  }
  throw new Error(`找不到空闲调试端口（${start}-${start + maxTries - 1}）`)
}

// Chromium 可能只监听 127.0.0.1，也可能只监听 [::1]，两个都探。
async function probeVersion(port) {
  for (const host of PROBE_HOSTS) {
    try { return await (await fetch(`http://${host}:${port}/json/version`)).json() } catch {}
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
  // 显式传 port 时只用该端口；否则从默认端口开始找空闲端口，失败再换下一个。
  const ports = args.port ? [args.port] : [...new Set([await pickFreePort(DEBUG_PORT), await pickFreePort(DEBUG_PORT + 1)])]
  let lastErr = null
  for (const port of ports) {
    try {
      const ver = await spawnChrome(port, width, height)
      await connectWs(ver.webSocketDebuggerUrl)
      const { targetId } = await send('Target.createTarget', { url: 'about:blank' }, null)
      const attached = await send('Target.attachToTarget', { targetId, flatten: true }, null)
      sessionId = attached.sessionId
      await send('Page.enable')
      await send('Runtime.enable')
      await send('DOM.enable')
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
  try { ws?.close() } catch {}
  try { proc?.kill('SIGKILL') } catch {}
  proc = null; ws = null; sessionId = null
  return { ok: true }
}

async function navigate(url, waitMs = 2000, readyText = null) {
  await send('Page.navigate', { url })
  await sleep(waitMs)
  if (readyText) await waitForText(readyText, 30000)
  return { url, path: await evalJs('location.pathname + location.search'), title: await evalJs('document.title') }
}

async function waitForText(text, timeoutMs = 30000) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    const t = await evalJs('document.body ? document.body.innerText : ""')
    if (t && t.includes(text)) return true
    await sleep(500)
  }
  return false
}

async function waitForSelector(selector, timeoutMs = 30000) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    if (await evalJs(`!!document.querySelector(${JSON.stringify(selector)})`)) return true
    await sleep(300)
  }
  return false
}

function textClickJs(text, tagHint) {
  return `(() => {
    const norm = s => (s || '').replace(/\\s+/g, '');
    const target = norm(${JSON.stringify(text)});
    const els = [...document.querySelectorAll(${JSON.stringify(tagHint || 'button,a,li,span,div')})];
    let el = els.find(e => norm(e.innerText) === target);
    if (!el) el = els.find(e => norm(e.innerText).includes(target) && e.offsetParent !== null);
    if (!el) return 'NOT_FOUND';
    el.scrollIntoView({block:'center'});
    el.click();
    return 'CLICKED';
  })()`
}

async function click(args) {
  if (args.selector) {
    const r = await evalJs(`(() => { const el=document.querySelector(${JSON.stringify(args.selector)}); if(!el) return 'NOT_FOUND'; el.scrollIntoView({block:'center'}); el.click(); return 'CLICKED'; })()`)
    return { result: r, selector: args.selector }
  }
  if (args.text) return { result: await evalJs(textClickJs(args.text, args.tags)), text: args.text }
  if (args.x !== undefined && args.y !== undefined) {
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: args.x, y: args.y, button: 'left', clickCount: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: args.x, y: args.y, button: 'left', clickCount: 1 })
    return { result: 'CLICKED', x: args.x, y: args.y }
  }
  throw new Error('click 需要 selector、text 或 x/y')
}

async function typeText(args) {
  const { selector, text, clear = true, enter = false } = args
  const r = await evalJs(`(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) return 'NOT_FOUND';
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    if (${clear}) setter.call(el, '');
    setter.call(el, ${JSON.stringify(text)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return 'TYPED';
  })()`)
  if (enter) {
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
  }
  return { result: r }
}

async function selectOption(labelText, optionText, selector) {
  const open = await evalJs(`(() => {
    const norm=s=>(s||'').replace(/\\s+/g,'').toLowerCase();
    let trigger=null;
    if (${JSON.stringify(selector || '')}) trigger=document.querySelector(${JSON.stringify(selector || '')});
    if (!trigger) {
      const labels=[...document.querySelectorAll('label,th,dt,span,div')]
        .filter(e=>e.offsetParent!==null && norm(e.innerText)===norm(${JSON.stringify(labelText)}));
      const label=labels[0];
      if (label) {
        const scope=label.closest('label,.form-item,.field,.field-wrap,tr,td,div')||document;
        trigger=scope.querySelector('select,[role=combobox],[aria-haspopup=listbox],[aria-haspopup=true],input:not([type=hidden]),button');
      }
      if (!trigger) trigger=document.querySelector('select,[role=combobox]');
    }
    if (!trigger) return 'NO_TRIGGER';
    if (trigger.tagName==='SELECT') {
      const opt=[...trigger.options].find(o=>norm(o.textContent)===norm(${JSON.stringify(optionText)}));
      if (!opt) return 'NO_OPTION';
      trigger.value=opt.value;
      trigger.dispatchEvent(new Event('input',{bubbles:true}));
      trigger.dispatchEvent(new Event('change',{bubbles:true}));
      return 'SELECTED_NATIVE';
    }
    trigger.scrollIntoView({block:'center'});
    trigger.click();
    return 'OPEN';
  })()`)
  if (open === 'SELECTED_NATIVE') return { result: open, labelText, optionText }
  if (open !== 'OPEN') return { result: open }
  await sleep(700)
  const picked = await evalJs(`(() => {
    const norm=s=>(s||'').replace(/\\s+/g,'');
    const target=norm(${JSON.stringify(optionText)});
    const cands=[...document.querySelectorAll('[role=option],li,option,[data-value],.option,.dropdown-item,.select-option')]
      .filter(e=>e.offsetParent!==null);
    let el=cands.find(e=>norm(e.innerText)===target);
    if(!el) el=cands.find(e=>norm(e.innerText).includes(target));
    if(!el) return 'NO_OPTION';
    el.scrollIntoView({block:'center'});
    el.click();
    return 'SELECTED';
  })()`)
  return { result: picked, labelText, optionText }
}

async function nextPage() {
  const r = await evalJs(`(() => {
    const norm=s=>(s||'').replace(/\\s+/g,'');
    const cands=[...document.querySelectorAll('[aria-label],[title],button,a,[role=button],.pagination-next,.next,.pager-next')];
    const isNext=e=>{
      const s=(e.getAttribute('aria-label')||'')+' '+(e.getAttribute('title')||'')+' '+(e.className||'')+' '+(e.innerText||'');
      return /下一页|下页|next|›|»|^\\s*>\\s*$/.test(s);
    };
    const el=cands.find(e=>e.offsetParent!==null && !e.disabled && e.getAttribute('aria-disabled')!=='true' && isNext(e));
    if(!el) return 'NOT_FOUND';
    el.scrollIntoView({block:'center'});
    el.click();
    return 'CLICKED';
  })()`)
  await sleep(1500)
  return { result: r }
}

async function screenshot(filePath, fullPage = false) {
  const params = { format: 'jpeg', quality: 80, captureBeyondViewport: !!fullPage }
  const cap = await send('Page.captureScreenshot', params)
  await fsp.mkdir(path.dirname(filePath), { recursive: true })
  await fsp.writeFile(filePath, Buffer.from(cap.data, 'base64'))
  return { ok: true, path: filePath, bytes: fs.statSync(filePath).size }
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

  const pickExpr = `(m) => {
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

  if (!fullPage && !crop) {
    await evalJs(`(() => {
      const pick = ${pickExpr}
      for (const m of ${JSON.stringify(marks)}) {
        const el = pick(m)
        if (el) { el.scrollIntoView({ block: 'center' }); break }
      }
      return 'ok'
    })()`)
    await sleep(300)
  }

  const raw = await evalJs(`(() => {
    const pick = ${pickExpr}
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

  const useDocCoords = fullPage || crop
  const symbols = (n) => (n >= 1 && n <= 20) ? String.fromCharCode(0x245F + n) : `[${n}]`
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

  const params = {
    format: args.format || 'png',
    captureBeyondViewport: useDocCoords,
  }
  if (params.format === 'jpeg') params.quality = args.quality ?? 80
  if (crop) {
    if (!found.length) throw new Error('没有可用标记，无法按 marks 裁剪')
    const labelRoom = 42
    const xs = found.map((b) => b.dx - b.pad - margin)
    const ys = found.map((b) => b.dy - b.pad - margin - labelRoom)
    const xe = found.map((b) => b.dx + b.w + b.pad + margin)
    const ye = found.map((b) => b.dy + b.h + b.pad + margin)
    const x = Math.max(0, Math.min(...xs))
    const y = Math.max(0, Math.min(...ys))
    params.clip = { x, y, width: Math.max(...xe) - x, height: Math.max(...ye) - y, scale: 1 }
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

const tools = [
  {
    name: 'browser_launch',
    description: '启动无头 Chromium（进程内复用一个实例）',
    inputSchema: { type: 'object', properties: { width: { type: 'number' }, height: { type: 'number' }, port: { type: 'number' } } },
  },
  {
    name: 'browser_navigate',
    description: '打开 URL，可等待指定文本出现',
    inputSchema: { type: 'object', properties: { url: { type: 'string' }, waitMs: { type: 'number' }, readyText: { type: 'string' } }, required: ['url'] },
  },
  {
    name: 'browser_click',
    description: '点击元素：按 selector、按可见文字或按坐标',
    inputSchema: { type: 'object', properties: { selector: { type: 'string' }, text: { type: 'string' }, tags: { type: 'string' }, x: { type: 'number' }, y: { type: 'number' } } },
  },
  {
    name: 'browser_type',
    description: '向输入框写入文本（触发 input/change）',
    inputSchema: { type: 'object', properties: { selector: { type: 'string' }, text: { type: 'string' }, clear: { type: 'boolean' }, enter: { type: 'boolean' } }, required: ['selector', 'text'] },
  },
  {
    name: 'browser_select',
    description: '选择下拉选项：支持原生 select 与自定义下拉，按字段标签与选项文字定位',
    inputSchema: { type: 'object', properties: { labelText: { type: 'string' }, optionText: { type: 'string' }, selector: { type: 'string' } }, required: ['labelText', 'optionText'] },
  },
  {
    name: 'browser_next_page',
    description: '点击分页“下一页”：按 aria-label、title、文字与常见分页类名查找',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'browser_wait_for',
    description: '等待文本或选择器出现',
    inputSchema: { type: 'object', properties: { text: { type: 'string' }, selector: { type: 'string' }, timeoutMs: { type: 'number' } } },
  },
  {
    name: 'browser_text',
    description: '读取页面或指定元素的 innerText',
    inputSchema: { type: 'object', properties: { selector: { type: 'string' } } },
  },
  {
    name: 'browser_eval',
    description: '在页面执行 JS 并返回结果',
    inputSchema: { type: 'object', properties: { expression: { type: 'string' } }, required: ['expression'] },
  },
  {
    name: 'browser_screenshot',
    description: '截图保存到本地路径',
    inputSchema: { type: 'object', properties: { path: { type: 'string' }, fullPage: { type: 'boolean' } }, required: ['path'] },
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
  },
  {
    name: 'browser_scroll',
    description: '滚动：坐标或元素滚入视野',
    inputSchema: { type: 'object', properties: { x: { type: 'number' }, y: { type: 'number' }, selector: { type: 'string' } } },
  },
  {
    name: 'browser_upload',
    description: '给 input[type=file] 设置本地文件',
    inputSchema: { type: 'object', properties: { selector: { type: 'string' }, filePath: { type: 'string' } }, required: ['selector', 'filePath'] },
  },
  {
    name: 'browser_set_storage',
    description: '写入 sessionStorage/localStorage（用于登录态注入）',
    inputSchema: { type: 'object', properties: { type: { type: 'string', enum: ['session', 'local'] }, key: { type: 'string' }, value: { type: 'string' } }, required: ['type', 'key', 'value'] },
  },
  {
    name: 'browser_close',
    description: '关闭浏览器',
    inputSchema: { type: 'object', properties: {} },
  },
]

async function runTool(name, args) {
  if (name === 'browser_launch') return launch(args)
  if (!ws) throw new Error('浏览器未启动，先调用 browser_launch')
  if (name === 'browser_navigate') return navigate(args.url, args.waitMs ?? 2000, args.readyText)
  if (name === 'browser_click') return click(args)
  if (name === 'browser_type') return typeText(args)
  if (name === 'browser_select') return selectOption(args.labelText, args.optionText, args.selector)
  if (name === 'browser_next_page') return nextPage()
  if (name === 'browser_wait_for') {
    if (args.selector) return { found: await waitForSelector(args.selector, args.timeoutMs ?? 30000) }
    if (args.text) return { found: await waitForText(args.text, args.timeoutMs ?? 30000) }
    throw new Error('需要 text 或 selector')
  }
  if (name === 'browser_text') {
    if (args.selector) return evalJs(`(() => { const el=document.querySelector(${JSON.stringify(args.selector)}); return el?el.innerText:null })()`)
    return evalJs('document.body ? document.body.innerText : ""')
  }
  if (name === 'browser_eval') return evalJs(args.expression)
  if (name === 'browser_screenshot') return screenshot(args.path, args.fullPage)
  if (name === 'browser_screenshot_marked') return screenshotMarked(args)
  if (name === 'browser_scroll') {
    if (args.selector) return { result: await evalJs(`(() => { const el=document.querySelector(${JSON.stringify(args.selector)}); if(!el) return 'NOT_FOUND'; el.scrollIntoView({block:'center'}); return 'SCROLLED'; })()`) }
    await evalJs(`window.scrollBy(${args.x || 0}, ${args.y || 0})`)
    return { ok: true }
  }
  if (name === 'browser_upload') return uploadFile(args.selector, args.filePath)
  if (name === 'browser_set_storage') {
    const store = args.type === 'local' ? 'localStorage' : 'sessionStorage'
    await evalJs(`${store}.setItem(${JSON.stringify(args.key)}, ${JSON.stringify(args.value)})`)
    return { ok: true, type: args.type, key: args.key }
  }
  if (name === 'browser_close') return close()
  throw new Error('未知工具：' + name)
}

function sendMsg(obj) { process.stdout.write(JSON.stringify(obj) + '\n') }

let buffer = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', async (chunk) => {
  buffer += chunk
  let idx
  while ((idx = buffer.indexOf('\n')) >= 0) {
    const line = buffer.slice(0, idx).trim()
    buffer = buffer.slice(idx + 1)
    if (!line) continue
    let msg
    try { msg = JSON.parse(line) } catch { continue }
    if (msg.id === undefined) continue
    try {
      if (msg.method === 'initialize') {
        sendMsg({ jsonrpc: '2.0', id: msg.id, result: { protocolVersion: '2024-11-05', capabilities: { tools: {} }, serverInfo: { name: 'chromium', version: '0.1.0' } } })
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
})
process.stdin.resume()
process.on('SIGTERM', async () => { await close(); process.exit(0) })
