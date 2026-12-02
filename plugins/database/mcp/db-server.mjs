#!/usr/bin/env node
/*
 * @Author: zhengrenfu
 * @Date: 2026-11-27 16:04:07
 * @LastEditors: zhengrenfu
 * @LastEditTime: 2026-11-27 16:04:07
 * @FilePath: \plugins\database\mcp\db-server.mjs
 * @Description: 数据库 MCP 服务，通过 Java JDBC 桥执行 MySQL 与虚谷的查询、DDL、表结构查看。
 */
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const CLI_JAR = path.join(HERE, '..', 'tools', 'DbCli.jar')

function loadConnections() {
  try {
    if (process.env.DB_CONNECTIONS) return JSON.parse(process.env.DB_CONNECTIONS)
    if (process.env.DB_CONFIG_FILE) return JSON.parse(fs.readFileSync(process.env.DB_CONFIG_FILE, 'utf8'))
  } catch (e) {
    throw new Error('连接配置解析失败：' + e.message)
  }
  return {}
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

function driverClasspath() {
  const parts = []
  if (process.env.DB_JDBC_CLASSPATH) parts.push(...process.env.DB_JDBC_CLASSPATH.split(path.delimiter).filter(Boolean))
  const m2 = path.join(os.homedir(), '.m2', 'repository')
  const xugu = findJars(path.join(m2, 'com', 'xugu', 'xugu-jdbc')).filter((p) => p.endsWith('.jar')).sort().pop()
  const mysql = [
    ...findJars(path.join(m2, 'com', 'mysql', 'mysql-connector-j')),
    ...findJars(path.join(m2, 'mysql', 'mysql-connector-java')),
  ].filter((p) => p.endsWith('.jar')).sort().pop()
  if (xugu) parts.push(xugu)
  if (mysql) parts.push(mysql)
  return parts
}

function runCli(req) {
  return new Promise((resolve, reject) => {
    const cp = [CLI_JAR, ...driverClasspath()].join(path.delimiter)
    const child = spawn('java', ['-cp', cp, 'DbCli'], { stdio: ['pipe', 'pipe', 'pipe'] })
    let out = ''
    let err = ''
    const timer = setTimeout(() => { child.kill('SIGKILL'); reject(new Error('数据库调用超时 120s')) }, 120000)
    child.stdout.on('data', (d) => { out += d.toString() })
    child.stderr.on('data', (d) => { err += d.toString() })
    child.on('error', (e) => { clearTimeout(timer); reject(e) })
    child.on('close', () => {
      clearTimeout(timer)
      try { resolve(JSON.parse(out)) } catch { reject(new Error(err || out || 'DbCli 无输出')) }
    })
    child.stdin.end(JSON.stringify(req))
  })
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

async function call(action, args = {}) {
  const cfg = args.connection ? (allConnections()[args.connection] ?? null) : inlineConnection(args)
  if (cfg === null) {
    throw new Error(`连接不存在：${args.connection}；已注册：${Object.keys(allConnections()).join(', ') || '无'}`)
  }
  const payload = resolvePassword({ ...cfg, ...args, action })
  delete payload.connection
  delete payload.cookie
  delete payload.passwordEnv
  const res = await runCli(payload)
  if (!res.ok) throw new Error(res.error || '数据库执行失败')
  return res
}

// 连接参数：既可用注册名，也可每次调用直接传库信息，不依赖配置文件。
const connProps = {
  connection: { type: 'string', description: '已注册连接名；不传则用 host/url 直连' },
  type: { type: 'string', enum: ['mysql', 'xugu'], description: '数据库类型，默认 mysql' },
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
    description: '注册连接，仅当前会话内存有效，不写任何文件',
    inputSchema: {
      type: 'object',
      properties: { name: { type: 'string' }, ...inlineProps },
      required: ['name'],
    },
  },
  {
    name: 'db_remove_connection',
    description: '移除本会话内存中注册的连接',
    inputSchema: { type: 'object', properties: { name: { type: 'string' } }, required: ['name'] },
  },
  {
    name: 'db_ping',
    description: '测试数据库连接并返回产品与版本',
    inputSchema: { type: 'object', properties: connProps },
  },
  {
    name: 'db_query',
    description: '执行查询 SQL，返回列名与行数据（默认最多 200 行）',
    inputSchema: {
      type: 'object',
      properties: { ...connProps, sql: { type: 'string' }, params: { type: 'array' }, maxRows: { type: 'number' } },
      required: ['sql'],
    },
  },
  {
    name: 'db_execute',
    description: '执行 DDL/DML，返回影响行数；SELECT 仍返回结果集',
    inputSchema: {
      type: 'object',
      properties: { ...connProps, sql: { type: 'string' }, params: { type: 'array' } },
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

async function runTool(name, args) {
  if (name === 'db_list_connections') {
    const envConns = loadConnections()
    const conns = allConnections()
    return Object.entries(conns).map(([k, v]) => ({
      name: k,
      source: runtimeConns.has(k) ? 'memory' : (envConns[k] ? 'env' : 'unknown'),
      type: v.type || 'mysql',
      host: v.host,
      port: v.port,
      database: v.database,
    }))
  }
  if (name === 'db_add_connection') {
    const { name: connName, ...cfg } = args
    if (!connName) throw new Error('缺少 name')
    if (!cfg.host && !cfg.url) throw new Error('缺少 host 或 url')
    runtimeConns.set(connName, cfg)
    return { ok: true, name: connName, scope: 'memory', note: '仅当前 MCP 进程有效，会话重启后需重新注册' }
  }
  if (name === 'db_remove_connection') {
    if (!runtimeConns.delete(args.name)) throw new Error('内存中没有该连接：' + args.name)
    return { ok: true, name: args.name }
  }
  if (name === 'db_ping') return call('ping', args)
  if (name === 'db_query') return call('query', { ...args, maxRows: args.maxRows || 200 })
  if (name === 'db_execute') return call('execute', args)
  if (name === 'db_list_tables') return call('list_tables', args)
  if (name === 'db_describe_table') return call('describe_table', args)
  if (name === 'db_list_schemas') return call('list_schemas', args)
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
        sendMsg({ jsonrpc: '2.0', id: msg.id, result: { protocolVersion: '2024-11-05', capabilities: { tools: {} }, serverInfo: { name: 'db', version: '0.1.0' } } })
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
