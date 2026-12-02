import test from 'node:test'
import assert from 'node:assert/strict'
import { annotateMarks, planCrop, status, symbols } from '../mcp/browser-server.mjs'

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

test('status：ok/found 与 result 同步', () => {
  assert.deepEqual(status('CLICKED', { selector: 'a' }), { result: 'CLICKED', ok: true, found: true, selector: 'a' })
  assert.deepEqual(status('NOT_FOUND'), { result: 'NOT_FOUND', ok: false, found: false })
})

test('导入模块不启动 stdio 服务', () => {
  assert.equal(process.stdin.listenerCount('data'), 0)
})
