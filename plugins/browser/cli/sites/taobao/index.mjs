// 淘宝/天猫站点：声明操作集合，把页面脚本、领域规则与运行时组合成用例。
// 新增站点照此结构实现，并在 sites/index.mjs 注册。

import { createRuntime } from '../../lib/runtime.mjs'
import { CaptchaError, LoginRequiredError, SiteError } from '../../lib/errors.mjs'
import {
  parsePriceText, parseReviewCount, parseShopHeader, pickSize,
} from '../../domains/commerce.mjs'
import {
  ITEM_CONTEXT, ITEM_READY, ITEM_STATE, SEARCH_CARDS, SEARCH_READY, normalizeCards, sizeItemsFromContext,
} from './page.mjs'

function badArgs(message) {
  throw new SiteError(message, { code: 'args' })
}

function normalizeSizeFilter(raw) {
  if (!raw) return null
  if (typeof raw !== 'object') badArgs('size 必须是对象')
  const width = Number(raw.width)
  const depth = Number(raw.depth)
  if (!Number.isFinite(width) || !Number.isFinite(depth)) badArgs('size 需要 width 与 depth')
  const maxWidth = raw.maxWidth == null ? null : Number(raw.maxWidth)
  const maxDepth = raw.maxDepth == null ? null : Number(raw.maxDepth)
  if (maxWidth != null && (!Number.isFinite(maxWidth) || maxWidth < width)) badArgs('maxWidth 必须不小于 width')
  if (maxDepth != null && (!Number.isFinite(maxDepth) || maxDepth < depth)) badArgs('maxDepth 必须不小于 depth')
  return { width, depth, maxWidth, maxDepth }
}

async function openItem(runtime, url) {
  await runtime.navigate(url)
  const state = await runtime.waitFor(ITEM_READY, { timeoutMs: 20000 })
  if (state === 'captcha') throw new CaptchaError()
  if (state === 'login') throw new LoginRequiredError()
  await runtime.assertNotBlocked()
}

async function search(args, ctx) {
  const query = typeof args.query === 'string' ? args.query.trim() : ''
  if (!query) badArgs('缺少字符串参数 query')
  const pages = Math.max(1, Math.min(10, Number(args.pages) || 1))
  const items = new Map()
  for (let page = 1; page <= pages; page++) {
    await ctx.runtime.navigate(`https://s.taobao.com/search?q=${encodeURIComponent(query)}&page=${page}`)
    await ctx.runtime.waitFor(SEARCH_READY, { timeoutMs: 20000 })
    await ctx.runtime.assertNotBlocked()
    const cards = normalizeCards(await ctx.runtime.eval(SEARCH_CARDS))
    for (const card of cards) if (!items.has(card.id)) items.set(card.id, card)
    if (!cards.length) break
  }
  return { site: 'taobao', query, pages, total: items.size, items: [...items.values()] }
}

async function item(args, ctx) {
  const id = typeof args.id === 'string' ? args.id.trim() : ''
  if (!id) badArgs('缺少字符串参数 id')
  const filter = normalizeSizeFilter(args.size)

  await openItem(ctx.runtime, `https://item.taobao.com/item.htm?id=${id}`)
  const info = await ctx.runtime.eval(ITEM_STATE)
  const context = await ctx.runtime.eval(ITEM_CONTEXT)
  const shop = parseShopHeader(info.shopText)
  const sizes = sizeItemsFromContext(context)
  const matched = filter ? pickSize(sizes, filter) : null

  let sku = null
  if (matched?.skuId) {
    await openItem(ctx.runtime, `https://item.taobao.com/item.htm?id=${id}&skuId=${matched.skuId}`)
    const skuInfo = await ctx.runtime.eval(ITEM_STATE)
    const price = parsePriceText(skuInfo.priceText)
    sku = { name: matched.name, skuId: matched.skuId, paid: price.paid, list: price.list }
  }

  return {
    site: 'taobao',
    id,
    title: info.title,
    url: info.url,
    shop: shop.shop,
    shopScore: shop.score,
    reviews: parseReviewCount(info.bodyText),
    price: parsePriceText(info.priceText),
    matchedSize: matched ? { name: matched.name, ...matched.size } : null,
    sku,
    sizes: sizes.map((s) => s.name),
  }
}

export const taobaoSite = {
  name: 'taobao',
  label: '淘宝/天猫',
  operations: {
    status: {
      description: '浏览器连接、当前页、登录与人机验证状态',
      run: async (_args, ctx) => ({ site: 'taobao', ...(await ctx.runtime.status()) }),
    },
    search: {
      description: '搜索商品并返回结果卡片；参数 query、pages',
      run: search,
    },
    item: {
      description: '打开商品页读规格/店铺/评价；参数 id、size{width,depth,maxWidth,maxDepth}',
      run: item,
    },
  },
  async createContext({ port, delayMs }) {
    const runtime = createRuntime({ port, delayMs, attachMatch: 'item.htm' })
    return { runtime, close: () => runtime.close() }
  },
}
