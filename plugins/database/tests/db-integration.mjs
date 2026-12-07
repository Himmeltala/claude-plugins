/*
 * @Author: Himmeltala
 * @Date: 2026-12-02 13:21:13
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-07 21:23:43
 * @FilePath: \plugins\database\tests\db-integration.mjs
 * @Description: 数据库 MCP 集成测试，覆盖 MySQL 与虚谷真实连接。
 */
import { spawn } from 'node:child_process'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SERVER = path.join(HERE, '..', 'mcp', 'db-server.mjs')

const host = process.env.DB_TEST_HOST
if (!host) {
  console.log('skip: 设置 DB_TEST_HOST、DB_TEST_USER 等环境变量后运行')
  process.exit(0)
}

const type = process.env.DB_TEST_TYPE || 'mysql'
const port = Number(process.env.DB_TEST_PORT || (type === 'xugu' ? 5138 : 3306))
const connection = {
  type,
  host,
  port,
  database: process.env.DB_TEST_DATABASE || '',
  user: process.env.DB_TEST_USER || '',
  password: process.env.DB_TEST_PASSWORD || '',
}

const selectOne = type === 'xugu'
  ? 'SELECT 1 AS n FROM DUAL'
  : 'SELECT 1 AS n'
const selectThree = type === 'xugu'
  ? 'SELECT 1 AS n FROM DUAL UNION ALL SELECT 2 AS n FROM DUAL UNION ALL SELECT 3 AS n FROM DUAL'
  : 'SELECT 1 AS n UNION ALL SELECT 2 AS n UNION ALL SELECT 3 AS n'

function startServer() {
  const child = spawn(process.execPath, [SERVER], {
    stdio: ['pipe', 'pipe', 'pipe'],
    env: { ...process.env, DB_CONNECTIONS: '', DB_CONFIG_FILE: '' },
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
  return { child, request }
}

function withTimeout(promise, ms = 30000) {
  let timer
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error('等待数据库响应超时')), ms)
  })
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer))
}

let nextId = 1

async function call(server, name, args) {
  const response = await withTimeout(server.request({
    jsonrpc: '2.0',
    id: nextId++,
    method: 'tools/call',
    params: { name, arguments: { ...connection, ...args } },
  }))
  const text = response.result.content[0].text
  if (response.result.isError) throw new Error(`${name}: ${text}`)
  return JSON.parse(text)
}

async function expectError(server, name, args, pattern) {
  const response = await withTimeout(server.request({
    jsonrpc: '2.0',
    id: nextId++,
    method: 'tools/call',
    params: { name, arguments: { ...connection, ...args } },
  }))
  const text = response.result.content[0].text
  if (!response.result.isError) throw new Error(`${name} 未按预期报错`)
  if (pattern && !pattern.test(text)) throw new Error(`${name} 错误信息不符：${text}`)
}

function require(condition, message) {
  if (!condition) throw new Error(message)
}

const server = startServer()
try {
  const ping = await call(server, 'db_ping', {})
  require(ping.ok === true, 'db_ping 未返回 ok')
  console.log(`ping ${ping.product || ''} ${ping.version || ''}`.trim())

  const single = await call(server, 'db_query', { sql: selectOne })
  require(single.rows.length === 1, '单行查询结果不符')
  require(single.writeGuard && single.writeGuard.sqlPrecheck === true, '缺少 writeGuard.sqlPrecheck')
  require(typeof single.writeGuard.driverReadOnly === 'boolean', '缺少 writeGuard.driverReadOnly')

  const limited = await call(server, 'db_query', { sql: selectThree, maxRows: 1 })
  require(limited.rowCount === 1, 'maxRows 未生效')
  require(limited.truncated === true, '截断标记未生效')

  await expectError(server, 'db_query', { sql: selectThree, maxRows: 6000 }, /maxRows 上限/)
  await expectError(server, 'db_describe_table', {}, /table 不能为空/)
  await expectError(server, 'db_query', { sql: 'INSERT INTO no_such_table (id) VALUES (1)' }, /db_query 只执行查询语句/)
  await expectError(server, 'db_query', { sql: 'DELETE FROM no_such_table' }, /db_query 只执行查询语句/)
  await expectError(server, 'db_execute', { sql: 'SELECT 1 FROM DUAL; SELECT 2 FROM DUAL' }, /一次只执行一条语句/)

  const schemas = await call(server, 'db_list_schemas', {})
  require(Array.isArray(schemas.schemas), 'schema 列表格式不符')

  console.log('integration OK')
} finally {
  server.child.stdin.end()
  server.child.kill()
}
