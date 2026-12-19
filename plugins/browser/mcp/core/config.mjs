/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:39:07
 * @FilePath: \plugins\browser\mcp\core\config.mjs
 * @Description: 环境变量、浏览器路径探测、端口探测与实例号解析
 */

// 配置与进程环境探测：只读常量和无状态函数。

import fs from 'node:fs'
import net from 'node:net'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'

function findChromium() {
  if (process.env.CHROMIUM_BIN) return process.env.CHROMIUM_BIN
  for (const candidate of [
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/google-chrome-stable',
    '/usr/bin/google-chrome',
    '/opt/google/chrome/chrome',
  ]) {
    try {
      fs.accessSync(candidate, fs.constants.X_OK)
      return candidate
    } catch {}
  }
  return '/usr/bin/chromium'
}

export const CHROMIUM = findChromium()
export const TESSERACT = process.env.TESSERACT_BIN || '/usr/bin/tesseract'
export const OCR_TIMEOUT_MS = 60000
export const PROFILE = process.env.BROWSER_PROFILE || '/tmp/claude-browser-profile'
export const DEBUG_PORT = Number(process.env.BROWSER_PORT || 9444)
export const PROBE_HOSTS = ['127.0.0.1', '[::1]']
export const DEFAULT_WAIT_MS = 2000
export const DEFAULT_TIMEOUT_MS = 30000
export const DEFAULT_EVAL_MAX_CHARS = 20000
export const SEND_TIMEOUT_MS = 60000

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// 版本号只认插件清单，避免与 serverInfo 各写一份后漂移。
export const PLUGIN_VERSION = (() => {
  try {
    const file = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../.claude-plugin/plugin.json')
    return JSON.parse(fs.readFileSync(file, 'utf8')).version || '0.1.0'
  } catch {
    return '0.1.0'
  }
})()

function isPortFree(port, host) {
  return new Promise((resolve) => {
    const srv = net.createServer()
    srv.unref()
    srv.once('error', (err) => resolve(err.code === 'EAFNOSUPPORT' || err.code === 'EADDRNOTAVAIL'))
    srv.once('listening', () => srv.close(() => resolve(true)))
    srv.listen(port, host)
  })
}

export async function isPortFreeAll(port) {
  for (const host of PROBE_HOSTS) {
    if (!(await isPortFree(port, host === '[::1]' ? '::1' : host))) return false
  }
  return true
}

// 从 start 起找 count 个 IPv4/IPv6 都空闲的端口；端口被其他会话的 Chromium 占用时不再硬撞。
// 探测与绑定之间仍有竞态，启动失败时换下一个候选端口。
export async function pickFreePorts(start, count, maxTries = 200) {
  const ports = []
  for (let port = start; port < start + maxTries && ports.length < count; port++) {
    if (await isPortFreeAll(port)) ports.push(port)
  }
  if (ports.length < count) throw new Error(`找不到 ${count} 个空闲调试端口（${start}-${start + maxTries - 1}）`)
  return ports
}

// Chromium 可能只监听 127.0.0.1，也可能只监听 [::1]，两个都探。
export async function probeVersion(port) {
  for (const host of PROBE_HOSTS) {
    try { return await (await fetch(`http://${host}:${port}/json/version`, { signal: AbortSignal.timeout(2000) })).json() } catch {}
  }
  return null
}

export function assertChromium() {
  try {
    fs.accessSync(CHROMIUM, fs.constants.X_OK)
  } catch {
    throw new Error(`Chromium 不存在：${CHROMIUM}，请安装 chromium 或设置环境变量 CHROMIUM_BIN 指向浏览器可执行文件`)
  }
}

// 有头模式必须有可用的显示服务；WSLg 等环境通常已有 :0 的 X socket 但 DISPLAY 未导出。
export function resolveDisplayEnv() {
  const env = { ...process.env }
  if (env.DISPLAY || env.WAYLAND_DISPLAY) return env
  if (fs.existsSync('/tmp/.X11-unix/X0')) return { ...env, DISPLAY: ':0' }
  return null
}

// 未指定实例时仅唯一实例可自动选中，多实例必须显式传 instanceId。
export function resolveInstanceId(ids, requested) {
  if (requested) {
    if (!ids.includes(requested)) throw new Error(`实例不存在：${requested}（现有：${ids.join(', ') || '无'}）`)
    return requested
  }
  if (ids.length === 1) return ids[0]
  if (ids.length === 0) throw new Error('浏览器未启动，先调用 browser_launch')
  throw new Error(`存在多个实例，请传 instanceId（现有：${ids.join(', ')}）`)
}
