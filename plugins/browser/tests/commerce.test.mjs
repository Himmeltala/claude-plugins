import test from 'node:test'
import assert from 'node:assert/strict'
import {
  parseSize, sizeMatches, parsePriceText, parseReviewCount, parseShopHeader, pickSize,
} from '../cli/domains/commerce.mjs'

test('parseSize 支持常见规格写法', () => {
  assert.deepEqual(parseSize('100x40x75cm'), { width: 100, depth: 40, height: 75 })
  assert.deepEqual(parseSize('100×45'), { width: 100, depth: 45, height: null })
  assert.deepEqual(parseSize('100x40x0cm'), { width: 100, depth: 40, height: null })
  assert.equal(parseSize('升降桌'), null)
})

test('sizeMatches 精确与上限两种口径', () => {
  const size = { width: 100, depth: 40, height: 75 }
  assert.equal(sizeMatches(size, { width: 100, depth: 40, maxWidth: null, maxDepth: null }), true)
  assert.equal(sizeMatches(size, { width: 100, depth: 40, maxWidth: 110, maxDepth: 45 }), true)
  assert.equal(sizeMatches({ width: 120, depth: 40 }, { width: 100, depth: 40, maxWidth: 110, maxDepth: 45 }), false)
  assert.equal(sizeMatches({ width: 110, depth: 45 }, { width: 100, depth: 40, maxWidth: 110, maxDepth: 45 }), true)
})

test('parsePriceText 读取补贴价与标价', () => {
  assert.deepEqual(parsePriceText('平台加补后￥177.5优惠前￥237.5'), { paid: 177.5, list: 237.5 })
  assert.deepEqual(parsePriceText('平台加补后 ￥ 93 起'), { paid: 93, list: null })
  assert.deepEqual(parsePriceText(''), { paid: null, list: null })
})

test('parseReviewCount 处理万与加号', () => {
  assert.equal(parseReviewCount('用户评价 · 800+ 近3个月'), 800)
  assert.equal(parseReviewCount('用户评价·1.2万+'), 12000)
  assert.equal(parseReviewCount('11人评价“很稳”'), 11)
  assert.equal(parseReviewCount('暂无评价'), null)
})

test('parseShopHeader 拆分店铺名与评分', () => {
  assert.deepEqual(parseShopHeader('静待花开家居 4.8 90天新增28条好评'), { shop: '静待花开家居', score: 4.8 })
  assert.deepEqual(parseShopHeader('某店'), { shop: '某店', score: null })
})

test('pickSize 选第一个命中规格', () => {
  const sizes = [
    { name: '120x40x75cm', size: { width: 120, depth: 40 } },
    { name: '100x45x75cm', size: { width: 100, depth: 45 } },
  ]
  const hit = pickSize(sizes, { width: 100, depth: 40, maxWidth: 110, maxDepth: 45 })
  assert.equal(hit.name, '100x45x75cm')
})
