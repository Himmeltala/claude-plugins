/*
 * @Author: Himmeltala
 * @Date: 2026-12-09 10:00:00
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-09 10:00:00
 * @FilePath: \plugins\browser\tests\protocol.test.mjs
 * @Description: 浏览器 MCP 协议层单元测试：版本协商、错误分类与参数校验
 */

import test from 'node:test'
import assert from 'node:assert/strict'
import { createProtocol, ParamError, validateArguments } from '../mcp/protocol.mjs'

const serverInfo = { name: 'chromium', version: '1.0.0' }
const tools = [
  {
    name: 'fake_global',
    description: '',
    inputSchema: {
      type: 'object',
      properties: {
        mode: { type: 'string', enum: ['a', 'b'] },
        count: { type: 'number' },
      },
      required: ['mode'],
    },
  },
]

function makeProtocol(callTool, boundTools = tools) {
  return createProtocol({ tools: boundTools, serverInfo, callTool: callTool || (() => ({ ok: true })) })
}

const request = (id, method, params) => ({ jsonrpc: '2.0', id, method, params })

test('initialize：客户端版本不受支持时返回服务端版本', async () => {
  const p = makeProtocol()
  const resp = await p.handle(request(1, 'initialize', { protocolVersion: '2025-06-18' }))
  assert.equal(resp.result.protocolVersion, '2024-11-05')
  assert.deepEqual(resp.result.capabilities, { tools: {} })
  assert.deepEqual(resp.result.serverInfo, serverInfo)
})

test('initialize：客户端版本受支持时原样返回', async () => {
  const p = makeProtocol()
  const resp = await p.handle(request(1, 'initialize', { protocolVersion: '2024-11-05' }))
  assert.equal(resp.result.protocolVersion, '2024-11-05')
})

test('ping 与 tools/list', async () => {
  const p = makeProtocol()
  assert.deepEqual((await p.handle(request(2, 'ping'))).result, {})
  const listing = await p.handle(request(3, 'tools/list'))
  assert.deepEqual(listing.result.tools, tools)
})

test('未知方法回 -32601', async () => {
  const p = makeProtocol()
  assert.equal((await p.handle(request(4, 'no/such'))).error.code, -32601)
})

test('未知工具回 -32602', async () => {
  const p = makeProtocol()
  const resp = await p.handle(request(5, 'tools/call', { name: 'no_such_tool', arguments: {} }))
  assert.equal(resp.error.code, -32602)
})

test('缺少必需参数回 -32602', async () => {
  const p = makeProtocol()
  const resp = await p.handle(request(6, 'tools/call', { name: 'fake_global', arguments: {} }))
  assert.equal(resp.error.code, -32602)
  assert.match(resp.error.message, /mode/)
})

test('参数类型错误回 -32602', async () => {
  const p = makeProtocol()
  const resp = await p.handle(request(7, 'tools/call', { name: 'fake_global', arguments: { mode: 'a', count: 'x' } }))
  assert.equal(resp.error.code, -32602)
})

test('枚举外取值回 -32602', async () => {
  const p = makeProtocol()
  const resp = await p.handle(request(8, 'tools/call', { name: 'fake_global', arguments: { mode: 'z' } }))
  assert.equal(resp.error.code, -32602)
})

test('参数不是对象回 -32602', async () => {
  const p = makeProtocol()
  const resp = await p.handle({ jsonrpc: '2.0', id: 9, method: 'tools/call', params: { name: 'fake_global', arguments: [1] } })
  assert.equal(resp.error.code, -32602)
})

test('params 不是对象回 -32602', async () => {
  const p = makeProtocol()
  const resp = await p.handle({ jsonrpc: '2.0', id: 10, method: 'ping', params: [1] })
  assert.equal(resp.error.code, -32602)
})

test('成功结果带 isError=false 与 JSON 文本', async () => {
  const p = makeProtocol(() => ({ ok: true, value: 1 }))
  const resp = await p.handle(request(11, 'tools/call', { name: 'fake_global', arguments: { mode: 'a' } }))
  assert.equal(resp.result.isError, false)
  assert.deepEqual(JSON.parse(resp.result.content[0].text), { ok: true, value: 1 })
})

test('字符串结果直接作为文本', async () => {
  const p = makeProtocol(() => 'plain')
  const resp = await p.handle(request(12, 'tools/call', { name: 'fake_global', arguments: { mode: 'a' } }))
  assert.equal(resp.result.content[0].text, 'plain')
})

test('工具执行错误回 isError=true 结果，而不是 JSON-RPC 错误', async () => {
  const p = makeProtocol(() => { throw new Error('页面加载失败') })
  const resp = await p.handle(request(13, 'tools/call', { name: 'fake_global', arguments: { mode: 'a' } }))
  assert.equal(resp.error, undefined)
  assert.equal(resp.result.isError, true)
  assert.equal(resp.result.content[0].text, '页面加载失败')
})

test('工具抛 ParamError 按协议错误 -32602 返回', async () => {
  const p = makeProtocol(() => { throw new ParamError('参数冲突') })
  const resp = await p.handle(request(14, 'tools/call', { name: 'fake_global', arguments: { mode: 'a' } }))
  assert.equal(resp.error.code, -32602)
})

test('通知不回应', async () => {
  const p = makeProtocol()
  assert.equal(await p.handle({ jsonrpc: '2.0', method: 'notifications/initialized' }), null)
})

test('响应 id 为 null 时仍视为请求', async () => {
  const p = makeProtocol()
  const resp = await p.handle({ jsonrpc: '2.0', id: null, method: 'ping' })
  assert.equal(resp.id, null)
  assert.deepEqual(resp.result, {})
})

test('非对象请求回 -32600', async () => {
  const p = makeProtocol()
  assert.equal((await p.handle([1])).error.code, -32600)
})

test('JSON 解析失败回 -32700', async () => {
  const p = makeProtocol()
  const resp = await p.handleLine('{bad json')
  assert.equal(resp.error.code, -32700)
  assert.equal(resp.id, null)
})

test('validateArguments：可选参数缺省通过', () => {
  assert.deepEqual(validateArguments(tools[0].inputSchema, { mode: 'b' }), { mode: 'b' })
})
