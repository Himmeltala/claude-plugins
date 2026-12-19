#!/usr/bin/env node
/*
 * @Author: Himmeltala
 * @Date: 2026-12-02 09:17:00
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\browser-server.mjs
 * @Description: MCP 服务入口：装配 manager、工具注册表与协议
 */

// MCP 入口：只负责装配 manager、工具注册表与协议，不承载具体工具逻辑。

import process from 'node:process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import { createProtocol } from './protocol.mjs'
import { PLUGIN_VERSION } from './core/config.mjs'
import { createBrowserManager } from './core/manager.mjs'
import { createToolRegistry } from './tools/index.mjs'

const manager = createBrowserManager()
const { registry, tools, callTool } = createToolRegistry(manager)
const SERVER_INFO = { name: 'chromium', version: PLUGIN_VERSION }
const protocol = createProtocol({ tools, serverInfo: SERVER_INFO, callTool })

function sendMsg(obj) { process.stdout.write(JSON.stringify(obj) + '\n') }

// 消息各自独立处理：同一实例内由实例队列串行，不同实例并行；协议细节交给协议层。
function startServer() {
  let buffer = ''
  let shuttingDown = false
  async function shutdown() {
    if (shuttingDown) return
    shuttingDown = true
    try { await manager.closeProcess() } finally { process.exit(0) }
  }
  process.stdin.setEncoding('utf8')
  process.stdin.on('data', (chunk) => {
    buffer += chunk
    let idx
    while ((idx = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, idx).trim()
      buffer = buffer.slice(idx + 1)
      if (!line) continue
      protocol.handleLine(line).then((response) => { if (response) sendMsg(response) })
    }
  })
  process.stdin.on('end', shutdown)
  process.stdin.on('error', shutdown)
  process.stdin.resume()
  process.on('SIGINT', shutdown)
  process.on('SIGTERM', shutdown)
}

// 作为入口运行时才接管 stdio；被测试导入时不启动服务。
const entryPath = process.argv[1] ? path.resolve(process.argv[1]) : ''
if (entryPath === fileURLToPath(import.meta.url)) startServer()

// 测试依赖的稳定导出。
export { registry, callTool }
