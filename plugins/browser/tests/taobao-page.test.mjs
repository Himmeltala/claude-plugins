import test from 'node:test'
import assert from 'node:assert/strict'
import { normalizeCards, sizeItemsFromContext } from '../cli/sites/taobao/page.mjs'

test('sizeItemsFromContext 展开 skuBase 规格与 skuId', () => {
  const ctx = {
    data: {
      skuBase: {
        props: [{ pid: '1', values: [
          { name: '100x40x75cm', vid: 11 },
          { name: '120x40x75cm', vid: 12 },
          { name: '白色', vid: 13 },
        ] }],
        skus: [{ propPath: '2:13;1:11', skuId: 101 }, { propPath: '1:12;2:13', skuId: 102 }],
      },
    },
  }
  const items = sizeItemsFromContext(ctx)
  assert.equal(items.length, 2)
  assert.equal(items[0].skuId, 101)
  assert.deepEqual(items[0].size, { width: 100, depth: 40, height: 75 })
})

test('sizeItemsFromContext 对空对象与无关对象返回空数组', () => {
  assert.deepEqual(sizeItemsFromContext(null), [])
  assert.deepEqual(sizeItemsFromContext({ data: { page: 'other' } }), [])
})

test('normalizeCards 提取标题、起价与评价数', () => {
  const cards = normalizeCards([
    { id: '1', text: '某升降桌 近7天1000+人逛过 “很稳” 11人评价“稳固” 通用 ¥ 237 .5 1000+人付款 店A' },
  ])
  assert.equal(cards[0].title, '某升降桌')
  assert.equal(cards[0].priceFrom, 237.5)
  assert.equal(cards[0].reviews, 11)
})
