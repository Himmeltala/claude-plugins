#!/usr/bin/env node
/*
 * @Author: zhengrenfu
 * @Date: 2026-11-27 16:04:07
 * @LastEditors: zhengrenfu
 * @LastEditTime: 2026-11-27 16:04:07
 * @FilePath: \plugins\database\mcp\db-server.mjs
 * @Description: 数据库 MCP 服务，通过 Java JDBC 桥执行 MySQL 与虚谷的查询、DDL、表结构查看。
 */
import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const PLUGIN_ROOT = path.join(HERE, '..')
const CLI_JAR = path.join(PLUGIN_ROOT, 'tools', 'DbCli.jar')

function readVersion() {
  try {
    const manifest = JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, '.claude-plugin', 'plugin.json'), 'utf8'))
    return manifest.version || '0.0.0'
  } catch {
    return '0.0.0'
  }
}

const VERSION = readVersion()
const DEFAULT_CONFIG_FILE = path.join(os.homedir(), '.config', 'claude-database', 'connections.json')

function configFile() {
  return process.env.DB_CONFIG_FILE || DEFAULT_CONFIG_FILE
}

function loadConnections() {
  try {
    if (process.env.DB_CONNECTIONS) return JSON.parse(process.env.DB_CONNECTIONS)
    const file = configFile()
    if (fs.existsSync(file)) return JSON.parse(fs.readFileSync(file, 'utf8'))
  } catch (e) {
    throw new Error('连接配置解析失败：' + e.message)
  }
  return {}
}

function persistConnections(connections) {
  const file = configFile()
  const dir = path.dirname(file)
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 })
  const temp = path.join(dir, `.connections.${process.pid}.tmp`)
  fs.writeFileSync(temp, JSON.stringify(connections, null, 2), { mode: 0o600 })
  fs.renameSync(temp, file)
  fs.chmodSync(file, 0o600)
  return file
}

function findJars(dir) {
  const out = []
  if (!fs.existsSync(dir)) return out
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, ent.name)
    if (ent.isDirectory()) out.push(...findJars(p))
    else if (ent.name.endsWith('.jar')) out.push(p)
  }
  return out
}

function compareVersions(a, b) {
  const pick = (file) => {
    const match = path.basename(file).match(/(\d+(?:\.\d+)*)\.jar$/)
    return match ? match[1].split('.').map(Number) : [0]
  }
  const left = pick(a)
  const right = pick(b)
  for (let i = 0; i < Math.max(left.length, right.length); i += 1) {
    const diff = (left[i] || 0) - (right[i] || 0)
    if (diff) return diff
  }
  return 0
}

function driverClasspath() {
  const explicit = (process.env.DB_JDBC_CLASSPATH || '').split(path.delimiter).filter(Boolean)
  if (explicit.length > 0) return explicit
  const parts = []
  const m2 = path.join(os.homedir(), '.m2', 'repository')
  const xugu = findJars(path.join(m2, 'com', 'xugu', 'xugu-jdbc')).filter((p) => p.endsWith('.jar')).sort(compareVersions).pop()
  const mysql = [
    ...findJars(path.join(m2, 'com', 'mysql', 'mysql-connector-j')),
    ...findJars(path.join(m2, 'mysql', 'mysql-connector-java')),
  ].filter((p) => p.endsWith('.jar')).sort(compareVersions).pop()
  if (xugu) parts.push(xugu)
  if (mysql) parts.push(mysql)
  return parts
}

const DRIVER_CLASSPATH = driverClasspath()

if (!fs.existsSync(CLI_JAR)) {
  console.error('database MCP 找不到 JDBC 桥：' + CLI_JAR)
  process.exit(2)
}
if (spawnSync('java', ['-version'], { stdio: 'ignore' }).error) {
  console.error('database MCP 需要 java（JDK 8 及以上）')
  process.exit(2)
}
if (DRIVER_CLASSPATH.length === 0) {
  console.error('警告：未在 ~/.m2 找到 JDBC 驱动，可用 DB_JDBC_CLASSPATH 指定')
}

const activeCalls = new Map()
const canceledRequests = new Set()

function runCli(req, requestKey) {
  return new Promise((resolve, reject) => {
    const cp = [CLI_JAR, ...DRIVER_CLASSPATH].join(path.delimiter)
    const child = spawn('java', ['-cp', cp, 'DbCli'], { stdio: ['pipe', 'pipe', 'pipe'] })
    if (requestKey) activeCalls.set(requestKey, child)
    let out = ''
    let err = ''
    const timer = setTimeout(() => {
      child.kill('SIGKILL')
      reject(new Error('数据库调用超时 120s'))
    }, 120000)
    child.stdout.on('data', (d) => { out += d.toString() })
    child.stderr.on('data', (d) => { err += d.toString() })
    child.on('error', (e) => {
      clearTimeout(timer)
      if (requestKey) activeCalls.delete(requestKey)
      reject(e)
    })
    child.on('close', () => {
      clearTimeout(timer)
      if (requestKey) activeCalls.delete(requestKey)
      if (requestKey && canceledRequests.delete(requestKey)) {
        const error = new Error('请求已取消')
        error.cancelled = true
        reject(error)
        return
      }
      try { resolve(JSON.parse(out)) } catch { reject(new Error(err || out || 'DbCli 无输出')) }
    })
    child.stdin.end(JSON.stringify(req))
  })
}

function cancelRequest(params) {
  const requestId = params && params.requestId
  if (requestId === undefined || requestId === null) return
  const key = String(requestId)
  canceledRequests.add(key)
  const child = activeCalls.get(key)
  if (child) child.kill('SIGKILL')
}

// 会话内注册的连接，仅存在内存，不落盘；MCP 进程重启即失效。
const runtimeConns = new Map()

function allConnections() {
  return { ...loadConnections(), ...Object.fromEntries(runtimeConns) }
}

function inlineConnection(args) {
  if (!args.host && !args.url) {
    throw new Error('缺少连接信息：传 connection（已注册名），或直接传 host/port/user/password，或传 url')
  }
  const { connection, cookie, ...cfg } = args
  return cfg
}

function resolvePassword(payload) {
  if (!payload.passwordEnv) return payload
  const v = process.env[payload.passwordEnv]
  if (v === undefined) throw new Error(`环境变量 ${payload.passwordEnv} 未设置`)
  return { ...payload, password: v }
}

async function call(action, args = {}, requestKey) {
  const cfg = args.connection ? (allConnections()[args.connection] ?? null) : inlineConnection(args)
  if (cfg === null) {
    throw new Error(`连接不存在：${args.connection}；已注册：${Object.keys(allConnections()).join(', ') || '无'}`)
  }
  const payload = resolvePassword({ ...cfg, ...args, action })
  delete payload.connection
  delete payload.cookie
  delete payload.passwordEnv
  const res = await runCli(payload, requestKey)
  if (!res.ok) throw new Error(res.error || '数据库执行失败')
  return res
}

// 连接参数：既可用注册名，也可每次调用直接传库信息，不依赖配置文件。
const connProps = {
  connection: { type: 'string', description: '已注册连接名；不传则用 host/url 直连' },
  type: { type: 'string', enum: ['mysql', 'mariadb', 'xugu'], description: '数据库类型，默认 mysql；mariadb 按 mysql 处理' },
  host: { type: 'string' },
  port: { type: 'number' },
  database: { type: 'string' },
  user: { type: 'string' },
  password: { type: 'string' },
  passwordEnv: { type: 'string', description: '从该环境变量读密码，避免明文出现在对话里' },
  url: { type: 'string', description: '完整 JDBC URL，优先于 host/port' },
}
const { connection: _connProp, ...inlineProps } = connProps

const tools = [
  {
    name: 'db_list_connections',
    description: '列出已注册的数据库连接（不返回密码）',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'db_add_connection',
    description: '注册连接；默认仅当前会话内存有效，persist=true 写入配置文件',
    inputSchema: {
      type: 'object',
      properties: {
        name: { type: 'string' },
        persist: { type: 'boolean', description: '写入 DB_CONFIG_FILE 或 ~/.config/claude-database/connections.json' },
        ...inlineProps,
      },
      required: ['name'],
    },
  },
  {
    name: 'db_remove_connection',
    description: '移除本会话内存中注册的连接；persist=true 同时从配置文件删除',
    inputSchema: {
      type: 'object',
      properties: {
        name: { type: 'string' },
        persist: { type: 'boolean', description: '同时从配置文件删除该连接' },
      },
      required: ['name'],
    },
  },
  {
    name: 'db_ping',
    description: '测试数据库连接并返回产品与版本',
    inputSchema: { type: 'object', properties: connProps },
  },
  {
    name: 'db_query',
    description: '执行只读查询（SELECT/WITH/SHOW/EXPLAIN 等），写语句在执行前被拦截并提示改用 db_execute；默认最多 200 行',
    inputSchema: {
      type: 'object',
      properties: {
        ...connProps,
        sql: { type: 'string' },
        params: { type: 'array' },
        maxRows: { type: 'number', description: '返回行数上限，默认 200，最大 5000' },
        maxLobChars: { type: 'number', description: '单个 LOB 列返回的最大字符/字节数，默认 100000，超出截断' },
      },
      required: ['sql'],
    },
  },
  {
    name: 'db_execute',
    description: '执行单条 DDL/DML，返回影响行数；SELECT 仍返回结果集。多语句会被拒绝，避免部分执行',
    inputSchema: {
      type: 'object',
      properties: {
        ...connProps,
        sql: { type: 'string' },
        params: { type: 'array' },
        maxRows: { type: 'number', description: 'SELECT 结果的返回行数上限，默认 200，最大 5000' },
        maxLobChars: { type: 'number', description: '单个 LOB 列返回的最大字符/字节数，默认 100000，超出截断' },
      },
      required: ['sql'],
    },
  },
  {
    name: 'db_list_tables',
    description: '列出表与视图',
    inputSchema: { type: 'object', properties: { ...connProps, schema: { type: 'string' } } },
  },
  {
    name: 'db_describe_table',
    description: '查看表字段：名称、类型、长度、是否可空、默认值',
    inputSchema: { type: 'object', properties: { ...connProps, table: { type: 'string' }, schema: { type: 'string' } }, required: ['table'] },
  },
  {
    name: 'db_list_schemas',
    description: '列出 schema',
    inputSchema: { type: 'object', properties: connProps },
  },
]

async function runTool(name, args, requestKey) {
  if (name === 'db_list_connections') {
    const envConns = loadConnections()
    const conns = allConnections()
    return Object.entries(conns).map(([k, v]) => ({
      name: k,
      source: runtimeConns.has(k) ? 'memory' : (process.env.DB_CONNECTIONS ? 'env' : (envConns[k] ? 'file' : 'unknown')),
      type: v.type || 'mysql',
      host: v.host,
      port: v.port,
      database: v.database,
    }))
  }
  if (name === 'db_add_connection') {
    const { name: connName, persist, ...cfg } = args
    if (!connName) throw new Error('缺少 name')
    if (!cfg.host && !cfg.url) throw new Error('缺少 host 或 url')
    if (cfg.type === 'xugu' && !cfg.database && !cfg.url) {
      throw new Error('虚谷连接必须给 database（库名），只给 host/port 时驱动会报 E50015')
    }
    const file = configFile()
    const fileConns = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : {}
    const replacedFile = Boolean(fileConns[connName])
    runtimeConns.set(connName, cfg)
    if (!persist) {
      return {
        ok: true,
        name: connName,
        scope: 'memory',
        note: replacedFile
          ? '已覆盖同名文件连接的内存版本，配置文件未改动；persist=true 才会写盘'
          : '仅当前 MCP 进程有效，会话重启后需重新注册；persist=true 可写入配置文件',
      }
    }
    persistConnections({ ...fileConns, [connName]: cfg })
    return {
      ok: true,
      name: connName,
      scope: 'file',
      path: file,
      note: cfg.password && !cfg.passwordEnv ? '密码以明文写入 600 权限配置文件，建议改用 passwordEnv' : '已写入配置文件',
    }
  }
  if (name === 'db_remove_connection') {
    const file = configFile()
    const fileConns = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : {}
    const removedMemory = runtimeConns.delete(args.name)
    let removedFile = false
    if (args.persist && Object.prototype.hasOwnProperty.call(fileConns, args.name)) {
      delete fileConns[args.name]
      persistConnections(fileConns)
      removedFile = true
    }
    if (!removedMemory && !removedFile) {
      const where = Object.prototype.hasOwnProperty.call(fileConns, args.name)
        ? '配置文件中有该连接，加 persist=true 可一并删除'
        : '内存与配置文件中都没有该连接'
      throw new Error('未移除：' + args.name + '；' + where)
    }
    return { ok: true, name: args.name, removedMemory, removedFile }
  }
  if (name === 'db_ping') return call('ping', args, requestKey)
  if (name === 'db_query') return call('query', { ...args, maxRows: args.maxRows || 200 }, requestKey)
  if (name === 'db_execute') return call('execute', args, requestKey)
  if (name === 'db_list_tables') return call('list_tables', args, requestKey)
  if (name === 'db_describe_table') return call('describe_table', args, requestKey)
  if (name === 'db_list_schemas') return call('list_schemas', args, requestKey)
  throw new Error('未知工具：' + name)
}

function sendMsg(obj) { process.stdout.write(JSON.stringify(obj) + '\n') }

function sendToolResult(id, text, isError = false) {
  sendMsg({ jsonrpc: '2.0', id, result: { content: [{ type: 'text', text }], isError } })
}

async function handleMessage(msg) {
  if (msg.id === undefined) return
  const key = String(msg.id)
  if (canceledRequests.delete(key)) return
  try {
    if (msg.method === 'initialize') {
      const protocolVersion = (msg.params && msg.params.protocolVersion) || '2024-11-05'
      sendMsg({ jsonrpc: '2.0', id: msg.id, result: { protocolVersion, capabilities: { tools: {} }, serverInfo: { name: 'db', version: VERSION } } })
    } else if (msg.method === 'tools/list') {
      sendMsg({ jsonrpc: '2.0', id: msg.id, result: { tools } })
    } else if (msg.method === 'tools/call') {
      const { name, arguments: args = {} } = msg.params || {}
      try {
        const result = await runTool(name, args, key)
        sendToolResult(msg.id, typeof result === 'string' ? result : JSON.stringify(result, null, 2))
      } catch (e) {
        if (e && e.cancelled) return
        sendToolResult(msg.id, e.message || '工具执行失败', true)
      }
    } else if (msg.method === 'ping') {
      sendMsg({ jsonrpc: '2.0', id: msg.id, result: {} })
    } else {
      sendMsg({ jsonrpc: '2.0', id: msg.id, error: { code: -32601, message: 'Method not found: ' + msg.method } })
    }
  } catch (e) {
    sendMsg({ jsonrpc: '2.0', id: msg.id, error: { code: -32603, message: e.message } })
  }
}

let buffer = ''
let queue = Promise.resolve()
process.stdin.setEncoding('utf8')
process.stdin.on('data', (chunk) => {
  buffer += chunk
  let idx
  while ((idx = buffer.indexOf('\n')) >= 0) {
    const line = buffer.slice(0, idx).trim()
    buffer = buffer.slice(idx + 1)
    if (!line) continue
    let msg
    try {
      msg = JSON.parse(line)
    } catch {
      sendMsg({ jsonrpc: '2.0', id: null, error: { code: -32700, message: 'JSON 解析失败' } })
      continue
    }
    if (msg.method === 'notifications/cancelled') {
      cancelRequest(msg.params)
      continue
    }
    queue = queue.then(() => handleMessage(msg)).catch((e) => {
      console.error('请求处理失败：' + (e && e.message ? e.message : e))
    })
  }
})
process.stdin.resume()
