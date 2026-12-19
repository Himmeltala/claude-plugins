/*
 * @Author: Himmeltala
 * @Date: 2026-12-02 13:19:31
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-07 21:52:41
 * @FilePath: \plugins\browser\tests\browser-server.test.mjs
 * @Description: 浏览器服务工具的单元测试
 */

import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { registry } from '../mcp/browser-server.mjs'
import { isPortFreeAll, resolveInstanceId } from '../mcp/core/config.mjs'
import { annotateMarks, planCrop, symbols } from '../mcp/lib/marks.mjs'
import { status } from '../mcp/lib/result.mjs'

const pluginRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

test('symbols：1-20 用圈号，其余用方括号', () => {
  assert.equal(symbols(1), '①')
  assert.equal(symbols(20), '⑳')
  assert.equal(symbols(21), '[21]')
  assert.equal(symbols(0), '[0]')
})

test('annotateMarks：编号、符号、显示文字与图例', () => {
  const raw = [
    { found: true, label: '' },
    { found: false, label: '缺失' },
    { found: true, label: 'B' },
  ]
  const { found, legend } = annotateMarks(raw, true)
  assert.equal(found.length, 2)
  assert.deepEqual(raw.map((b) => b.no), [1, 0, 2])
  assert.deepEqual(raw.map((b) => b.symbol), ['①', '', '②'])
  assert.deepEqual(raw.map((b) => b.display), ['①', '缺失', '② B'])
  assert.deepEqual(legend, ['① 标记 1', '② B'])
})

test('annotateMarks：关闭编号时不加符号', () => {
  const raw = [{ found: true, label: 'A' }, { found: true, label: '' }]
  const { legend } = annotateMarks(raw, false)
  assert.deepEqual(raw.map((b) => b.display), ['A', ''])
  assert.deepEqual(legend, ['A', '标记 2'])
})

test('planCrop：按标记范围加留白并从 0 截断', () => {
  const found = [{ dx: 48, dy: 48, w: 46.390625, h: 21, pad: 4 }]
  assert.deepEqual(planCrop(found, 24), { x: 20, y: 0, width: 102.390625, height: 97, scale: 1 })
})

test('status：ok/found 跟随页面返回的 code', () => {
  assert.deepEqual(status({ code: 'CLICKED', ok: true }, { selector: 'a' }), { result: 'CLICKED', ok: true, found: true, selector: 'a' })
  assert.deepEqual(status({ code: 'NOT_FOUND', ok: false }), { result: 'NOT_FOUND', ok: false, found: false })
})

test('导入模块不启动 stdio 服务', () => {
  assert.equal(process.stdin.listenerCount('data'), 0)
})

test('registry：名称唯一、字段齐全', () => {
  const names = registry.map((t) => t.name)
  assert.equal(new Set(names).size, names.length)
  for (const t of registry) {
    assert.match(t.name, /^browser_/)
    assert.equal(typeof t.description, 'string')
    assert.ok(t.description.length > 0)
    assert.equal(t.inputSchema.type, 'object')
    assert.equal(typeof t.run, 'function')
  }
})

test('README 列出全部工具', () => {
  const readme = fs.readFileSync(path.join(pluginRoot, 'README.md'), 'utf8')
  for (const t of registry) assert.ok(readme.includes(t.name), `README 缺少 ${t.name}`)
})

test('文档只引用已注册工具', () => {
  const names = new Set(registry.map((t) => t.name))
  for (const file of ['README.md', 'skills/headless-browser/SKILL.md']) {
    const text = fs.readFileSync(path.join(pluginRoot, file), 'utf8')
      .replaceAll('mcp__plugin_browser_chromium__', '')
    for (const m of text.matchAll(/browser_[a-z_]+/g)) {
      assert.ok(names.has(m[0]), `${file} 引用了未注册工具 ${m[0]}`)
    }
  }
})

test('isPortFreeAll：占用时 false，释放后 true', async () => {
  const srv = net.createServer()
  await new Promise((res) => srv.listen(0, '127.0.0.1', res))
  const port = srv.address().port
  assert.equal(await isPortFreeAll(port), false)
  await new Promise((res) => srv.close(res))
  assert.equal(await isPortFreeAll(port), true)
})

test('resolveInstanceId：单实例免传', () => {
  assert.equal(resolveInstanceId(['b1']), 'b1')
})

test('resolveInstanceId：多实例必须指定', () => {
  assert.throws(() => resolveInstanceId(['b1', 'b2']), /存在多个实例，请传 instanceId（现有：b1, b2）/)
})

test('resolveInstanceId：无实例提示先启动', () => {
  assert.throws(() => resolveInstanceId([]), /浏览器未启动，先调用 browser_launch/)
})

test('resolveInstanceId：未知实例报错', () => {
  assert.throws(() => resolveInstanceId(['b1'], 'b9'), /实例不存在：b9（现有：b1）/)
})

test('resolveInstanceId：指定实例直接返回', () => {
  assert.equal(resolveInstanceId(['b1', 'b2'], 'b2'), 'b2')
})
