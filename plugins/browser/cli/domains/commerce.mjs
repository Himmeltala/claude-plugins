// 共享领域规则：电商页面通用的规格、价格、评价与店铺评分解析。
// 纯函数，不接触浏览器；非电商站点不应依赖本模块。

const SIZE_RE = /(\d{2,3}(?:\.\d+)?)\s*[x×*]\s*(\d{2,3}(?:\.\d+)?)(?:\s*[x×*]\s*(\d{2,3}(?:\.\d+)?))?/

/** 解析“100x40x75cm”这类规格名，缺省或 0 的高度记为 null。 */
export function parseSize(name) {
  const m = String(name ?? '').replace(/\s+/g, '').match(SIZE_RE)
  if (!m) return null
  const height = m[3] && Number(m[3]) > 0 ? Number(m[3]) : null
  return { width: Number(m[1]), depth: Number(m[2]), height }
}

/** 名称是否像“宽×深×高”规格。 */
export function isSizeLike(name) {
  return SIZE_RE.test(String(name ?? ''))
}

/**
 * 尺寸过滤条件：width/depth 为目标值，maxWidth/maxDepth 为允许上限。
 * 只给 width/depth 时按精确值匹配。
 */
export function sizeMatches(size, filter) {
  if (!size || !filter) return false
  const exactWidth = filter.maxWidth == null
  const exactDepth = filter.maxDepth == null
  const widthOk = exactWidth ? size.width === filter.width : size.width >= filter.width && size.width <= filter.maxWidth
  const depthOk = exactDepth ? size.depth === filter.depth : size.depth >= filter.depth && size.depth <= filter.maxDepth
  return widthOk && depthOk
}

/** “平台加补后￥177.5优惠前￥237.5” → { paid, list }；“￥93 起” → paid 93、list null。 */
export function parsePriceText(text) {
  const nums = [...String(text ?? '').matchAll(/[￥¥]\s*([\d.]+)/g)].map((m) => Number(m[1]))
  return { paid: nums[0] ?? null, list: nums[1] ?? null }
}

/** 评价数：“用户评价·800+”“1.2万+”“11人评价” → 数字；万按 10000 换算。 */
export function parseReviewCount(text) {
  const src = String(text ?? '')
  const m = src.match(/用户评价[^\d]{0,8}([\d.]+)\s*(万)?\+?/) || src.match(/([\d.]+)\s*(万)?\+?\s*人评价/)
  if (!m) return null
  const value = Number(m[1]) * (m[2] ? 10000 : 1)
  return Number.isFinite(value) ? value : null
}

/** 店铺头：“静待花开家居 4.8 90天新增…” → { shop, score }。 */
export function parseShopHeader(text) {
  const src = String(text ?? '').replace(/\s+/g, ' ').trim()
  const m = src.match(/^(.+?)\s(\d\.\d)(?:\s|$)/)
  if (!m) return { shop: src.slice(0, 30) || null, score: null }
  return { shop: m[1], score: Number(m[2]) }
}

/** 从规格列表里选第一个满足尺寸条件的规格。 */
export function pickSize(sizes, filter) {
  return (sizes || []).find((s) => sizeMatches(s.size, filter)) || null
}

/** 解析列表卡片里的起价与评价数，用于搜索阶段粗筛。 */
export function parseCard(text) {
  const priceMatch = String(text ?? '').match(/[￥¥]\s*(\d+(?:\s*\.\s*\d+)?)/)
  return {
    price: priceMatch ? Number(priceMatch[1].replace(/\s/g, '')) : null,
    reviews: parseReviewCount(text),
  }
}
