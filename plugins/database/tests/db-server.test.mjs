/*
 * @Author: Himmeltala
 * @Date: 2026-12-02 13:02:41
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-07 21:23:43
 * @FilePath: \plugins\database\tests\db-server.test.mjs
 * @Description: 数据库 MCP 协议单元测试，覆盖工具列表、错误处理与结果截断。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SERVER = path.join(HERE, '..', 'mcp', 'db-server.mjs')
const JAR = path.join(HERE, '..', 'tools', 'DbCli.jar')
const TOOL_NAMES = [
  'db_add_connection',
  'db_describe_table',
  'db_execute',
  'db_list_connections',
  'db_list_schemas',
  'db_list_tables',
  'db_ping',
  'db_query',
  'db_remove_connection',
]

function startServer(overrides = {}) {
  const child = spawn(process.execPath, [SERVER], {
    stdio: ['pipe', 'pipe', 'pipe'],
    env: { ...process.env, DB_CONNECTIONS: '', DB_CONFIG_FILE: '', ...overrides },
  })
  let buffer = ''
  const waiters = []

  child.stdout.setEncoding('utf8')
  child.stdout.on('data', (chunk) => {
    buffer += chunk
    let index
    while ((index = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, index).trim()
      buffer = buffer.slice(index + 1)
      if (!line) continue
      const waiter = waiters.shift()
      if (waiter) waiter(JSON.parse(line))
    }
  })

  function next() {
    return new Promise((resolve) => waiters.push(resolve))
  }

  function request(payload) {
    const response = next()
    child.stdin.write(JSON.stringify(payload) + '\n')
    return response
  }

  function sendRaw(line) {
    child.stdin.write(line + '\n')
  }

  return { child, next, request, sendRaw }
}

function close(server) {
  server.child.stdin.end()
  server.child.kill()
}

test('initialize reports plugin version and tools list', async () => {
  const server = startServer()
  try {
    const init = await server.request({
      jsonrpc: '2.0', id: 1, method: 'initialize',
      params: { protocolVersion: '2024-11-05', capabilities: {}, clientInfo: { name: 'test', version: '0' } },
    })
    const manifest = JSON.parse(fs.readFileSync(path.join(HERE, '..', '.claude-plugin', 'plugin.json'), 'utf8'))
    assert.equal(init.result.serverInfo.name, 'db')
    assert.equal(init.result.serverInfo.version, manifest.version)

    const listing = await server.request({ jsonrpc: '2.0', id: 2, method: 'tools/list' })
    assert.deepEqual(listing.result.tools.map((tool) => tool.name).sort(), TOOL_NAMES)
  } finally {
    close(server)
  }
})

test('malformed JSON returns parse error instead of hanging', async () => {
  const server = startServer()
  try {
    const response = server.next()
    server.sendRaw('{')
    const result = await response
    assert.equal(result.error.code, -32700)
  } finally {
    close(server)
  }
})

test('unknown tool returns a tool error result', async () => {
  const server = startServer()
  try {
    const response = await server.request({
      jsonrpc: '2.0', id: 3, method: 'tools/call',
      params: { name: 'no_such_tool', arguments: {} },
    })
    assert.equal(response.result.isError, true)
    assert.match(response.result.content[0].text, /未知工具/)
  } finally {
    close(server)
  }
})

test('java bridge self-test passes', () => {
  const result = spawnSync('java', ['-cp', JAR, 'DbCliTest'], { encoding: 'utf8' })
  assert.equal(result.status, 0, result.stderr || result.stdout)
  assert.match(result.stdout, /self-test OK/)
})

let nextId = 10

async function callTool(server, name, args) {
  return server.request({
    jsonrpc: '2.0',
    id: nextId++,
    method: 'tools/call',
    params: { name, arguments: args },
  })
}

function textOf(response) {
  return response.result.content[0].text
}

function payloadOf(response) {
  return JSON.parse(textOf(response))
}

function withTimeout(promise, ms = 2000) {
  let timer
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error('等待响应超时')), ms)
  })
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer))
}

const CONNECTION_TOOLS = [
  'db_ping',
  'db_query',
  'db_execute',
  'db_list_tables',
  'db_describe_table',
  'db_list_schemas',
]

for (const name of CONNECTION_TOOLS) {
  test(`${name} reaches connection resolution`, async () => {
    const server = startServer()
    try {
      const args = name === 'db_query' || name === 'db_execute'
        ? { sql: 'select 1' }
        : name === 'db_describe_table' ? { table: 't' } : {}
      const response = await callTool(server, name, args)
      assert.equal(response.result.isError, true)
      assert.match(textOf(response), /缺少连接信息/)
    } finally {
      close(server)
    }
  })
}

test('connection registry supports add, list and remove', async () => {
  const server = startServer()
  try {
    let response = await callTool(server, 'db_list_connections', {})
    assert.deepEqual(payloadOf(response), [])

    response = await callTool(server, 'db_add_connection', {
      name: 'dev', host: '127.0.0.1', port: 3306, database: 'app', user: 'u',
    })
    assert.equal(payloadOf(response).ok, true)

    response = await callTool(server, 'db_list_connections', {})
    const listed = payloadOf(response)
    assert.equal(listed.length, 1)
    assert.equal(listed[0].name, 'dev')
    assert.equal(listed[0].source, 'memory')

    response = await callTool(server, 'db_remove_connection', { name: 'dev' })
    assert.equal(payloadOf(response).ok, true)
    response = await callTool(server, 'db_list_connections', {})
    assert.deepEqual(payloadOf(response), [])
  } finally {
    close(server)
  }
})

test('db_add_connection persist writes config file', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'db-conf-'))
  const file = path.join(dir, 'connections.json')
  const server = startServer({ DB_CONFIG_FILE: file })
  try {
    const response = await callTool(server, 'db_add_connection', {
      name: 'saved', host: '127.0.0.1', port: 3306, database: 'app', user: 'u', persist: true,
    })
    const payload = payloadOf(response)
    assert.equal(payload.ok, true)
    assert.equal(payload.scope, 'file')
    assert.equal(payload.path, file)
    const saved = JSON.parse(fs.readFileSync(file, 'utf8'))
    assert.equal(saved.saved.host, '127.0.0.1')
    assert.equal(fs.statSync(file).mode & 0o777, 0o600)
  } finally {
    close(server)
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('db_remove_connection reports why nothing was removed', async () => {
  const server = startServer()
  try {
    let response = await callTool(server, 'db_remove_connection', { name: 'nope' })
    assert.equal(response.result.isError, true)
    assert.match(textOf(response), /未移除/)

    await callTool(server, 'db_add_connection', { name: 'dev', host: '127.0.0.1' })
    response = await callTool(server, 'db_remove_connection', { name: 'dev' })
    const payload = payloadOf(response)
    assert.equal(payload.removedMemory, true)
    assert.equal(payload.removedFile, false)
  } finally {
    close(server)
  }
})

test('db_remove_connection persist also deletes file entry', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'db-conf-'))
  const file = path.join(dir, 'connections.json')
  const server = startServer({ DB_CONFIG_FILE: file })
  try {
    await callTool(server, 'db_add_connection', { name: 'saved', host: '127.0.0.1', persist: true })
    const response = await callTool(server, 'db_remove_connection', { name: 'saved', persist: true })
    const payload = payloadOf(response)
    assert.equal(payload.removedMemory, true)
    assert.equal(payload.removedFile, true)
    assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')), {})
  } finally {
    close(server)
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('db_add_connection rejects xugu without database', async () => {
  const server = startServer()
  try {
    const response = await callTool(server, 'db_add_connection', { name: 'xg', type: 'xugu', host: '127.0.0.1' })
    assert.equal(response.result.isError, true)
    assert.match(textOf(response), /database/)
  } finally {
    close(server)
  }
})

test('cancelled queued request produces no response', async () => {
  const server = startServer()
  try {
    server.sendRaw(JSON.stringify({
      jsonrpc: '2.0',
      method: 'notifications/cancelled',
      params: { requestId: 77 },
    }))
    server.sendRaw(JSON.stringify({
      jsonrpc: '2.0', id: 77, method: 'tools/call',
      params: { name: 'db_query', arguments: { sql: 'select 1' } },
    }))
    const response = server.next()
    server.sendRaw(JSON.stringify({ jsonrpc: '2.0', id: 78, method: 'tools/list' }))
    const result = await withTimeout(response)
    assert.equal(result.id, 78)
  } finally {
    close(server)
  }
})
