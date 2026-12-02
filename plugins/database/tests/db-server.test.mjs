import test from 'node:test'
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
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

function startServer() {
  const child = spawn(process.execPath, [SERVER], { stdio: ['pipe', 'pipe', 'pipe'] })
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
    assert.equal(init.result.serverInfo.name, 'db')
    assert.equal(init.result.serverInfo.version, '0.2.3')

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

test('db_query without connection info returns a tool error result', async () => {
  const server = startServer()
  try {
    const response = await server.request({
      jsonrpc: '2.0', id: 4, method: 'tools/call',
      params: { name: 'db_query', arguments: { sql: 'select 1' } },
    })
    assert.equal(response.result.isError, true)
    assert.match(response.result.content[0].text, /缺少连接信息/)
  } finally {
    close(server)
  }
})
