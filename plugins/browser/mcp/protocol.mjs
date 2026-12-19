/*
 * @Author: Himmeltala
 * @Date: 2026-12-09 10:00:00
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-09 10:00:00
 * @FilePath: \plugins\browser\mcp\protocol.mjs
 * @Description: MCP JSON-RPC 协议层：生命周期协商、参数校验、请求分发与错误分类
 */

export const DEFAULT_PROTOCOL = '2025-06-18'
export const SUPPORTED_PROTOCOLS = new Set(['2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25'])

// 参数校验失败：MCP 规范把 Invalid arguments 列为协议错误，回 JSON-RPC -32602。
export class ParamError extends Error {}

const ok = (id, result) => ({ jsonrpc: '2.0', id, result })
const fail = (id, code, message) => ({ jsonrpc: '2.0', id, error: { code, message } })
const toolText = (text, isError) => ({ content: [{ type: 'text', text }], isError })

function matchesType(value, type) {
  if (type === 'integer') return Number.isInteger(value)
  if (type === 'number') return typeof value === 'number' && Number.isFinite(value)
  if (type === 'array') return Array.isArray(value)
  if (type === 'object') return typeof value === 'object' && value !== null && !Array.isArray(value)
  if (type === 'null') return value === null
  return typeof value === type
}

// 按 inputSchema 校验必需项、顶层类型与枚举；嵌套结构由工具自行判断。
export function validateArguments(inputSchema, args) {
  if (args === undefined || args === null) args = {}
  if (typeof args !== 'object' || Array.isArray(args)) throw new ParamError('arguments 必须是对象')
  const schema = inputSchema || {}
  const properties = schema.properties || {}
  for (const key of schema.required || []) {
    if (args[key] === undefined || args[key] === null) throw new ParamError(`缺少参数 ${key}`)
  }
  for (const [key, value] of Object.entries(args)) {
    if (value === undefined) continue
    const spec = properties[key]
    if (!spec) continue
    if (spec.type && !matchesType(value, spec.type)) throw new ParamError(`参数 ${key} 必须是 ${spec.type}`)
    if (spec.enum && !spec.enum.includes(value)) throw new ParamError(`参数 ${key} 必须是 ${spec.enum.join('、')} 之一`)
  }
  return args
}

// 协议层不接触浏览器与 stdio：注册表与工具执行由调用方注入。
export function createProtocol({ tools, serverInfo, callTool }) {
  const byName = new Map(tools.map((tool) => [tool.name, tool]))

  async function call(id, params) {
    const name = params.name
    if (typeof name !== 'string' || !name) return fail(id, -32602, '缺少参数 name')
    const tool = byName.get(name)
    if (!tool) return fail(id, -32602, `未知工具：${name}`)
    let args
    try {
      args = validateArguments(tool.inputSchema, params.arguments)
    } catch (e) {
      return fail(id, -32602, e.message)
    }
    try {
      const result = await callTool(name, args)
      return ok(id, toolText(typeof result === 'string' ? result : JSON.stringify(result, null, 2), false))
    } catch (e) {
      if (e instanceof ParamError) return fail(id, -32602, e.message)
      return ok(id, toolText(e?.message || String(e), true))
    }
  }

  async function handle(msg) {
    if (!msg || typeof msg !== 'object' || Array.isArray(msg)) return fail(null, -32600, '请求必须是 JSON 对象')
    if (msg.jsonrpc !== '2.0') return fail(null, -32600, 'jsonrpc 必须是 2.0')
    if (!('id' in msg)) return null
    const id = msg.id
    if (id !== null && typeof id !== 'string' && typeof id !== 'number') return fail(null, -32600, 'id 必须是字符串、数字或 null')
    if (typeof msg.method !== 'string' || !msg.method) return fail(id, -32600, 'method 必须是非空字符串')
    const rawParams = msg.params
    if (rawParams !== undefined && rawParams !== null && (typeof rawParams !== 'object' || Array.isArray(rawParams))) {
      return fail(id, -32602, 'params 必须是对象')
    }
    const params = rawParams || {}
    if (msg.method === 'initialize') {
      // 规范：支持客户端版本则回同版本，不支持则回自己支持的最新版本
      const version = SUPPORTED_PROTOCOLS.has(params.protocolVersion) ? params.protocolVersion : DEFAULT_PROTOCOL
      return ok(id, { protocolVersion: version, capabilities: { tools: {} }, serverInfo })
    }
    if (msg.method === 'ping') return ok(id, {})
    if (msg.method === 'tools/list') return ok(id, { tools })
    if (msg.method === 'tools/call') return call(id, params)
    return fail(id, -32601, `未知方法：${msg.method}`)
  }

  async function handleLine(line) {
    let msg
    try {
      msg = JSON.parse(line)
    } catch {
      return fail(null, -32700, 'JSON 解析失败')
    }
    try {
      return await handle(msg)
    } catch (e) {
      return fail(msg && typeof msg === 'object' && 'id' in msg ? msg.id : null, -32603, e?.message || String(e))
    }
  }

  return { handle, handleLine }
}
