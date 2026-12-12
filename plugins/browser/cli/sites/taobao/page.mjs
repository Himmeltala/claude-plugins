// 淘宝页面脚本与字段整理。只处理 DOM/内嵌数据，不做导航与节流。

import { isSizeLike, parseCard, parseSize } from '../../domains/commerce.mjs'

export const SEARCH_CARDS = `(() => {
  const seen = new Set();
  const out = [];
  document.querySelectorAll('a[href*="item.htm?id="]').forEach((a) => {
    const m = a.href.match(/[?&]id=(\\d+)/);
    if (!m || seen.has(m[1])) return;
    const text = (a.innerText || '').replace(/\\s+/g, ' ').trim();
    if (text.length < 8) return;
    seen.add(m[1]);
    out.push({ id: m[1], text: text.slice(0, 500) });
  });
  return out;
})()`

export const ITEM_STATE = `(() => {
  const title = document.title || '';
  const body = document.body.innerText || '';
  const shopEl = document.querySelector('[class*="shopHeader--"]');
  const priceEl = document.querySelector('[class*="normalPrice--"], [class*="highlightPrice--"]');
  return {
    title, url: location.href,
    shopText: shopEl ? shopEl.innerText.replace(/\\s+/g, ' ').trim() : '',
    priceText: priceEl ? priceEl.innerText.replace(/\\s+/g, ' ').trim() : '',
    bodyText: body,
  };
})()`

export const ITEM_CONTEXT = `(() => window.__ICE_APP_CONTEXT__ || null)()`

export const ITEM_READY = `(() => {
  if (/CAPTCHA/i.test(document.title || '')) return 'captcha';
  if (/login\\.|passport\\./.test(location.href)) return 'login';
  return document.querySelector('[class*="shopHeader--"]') ? 'ready' : '';
})()`

export const SEARCH_READY = `(() => {
  const body = document.body.innerText || '';
  if (/CAPTCHA/i.test(document.title || '') || body.includes('Please drag the slider')) return 'captcha';
  if (document.querySelector('a[href*="item.htm?id="]')) return 'ready';
  if (/login\\.|passport\\./.test(location.href)) return 'login';
  return '';
})()`

/** 淘宝列表卡片第一段文案即标题，后续是卖点与标签。 */
export function cardTitle(text) {
  const src = String(text ?? '').trim()
  const cut = src.split(/[“"]/)[0].split(' 近')[0].split(' 入选')[0]
  return cut.trim().slice(0, 80) || null
}

/** 把页面抓到的原始卡片整理成稳定结构。 */
export function normalizeCards(cards) {
  return (cards || []).map((card) => {
    const parsed = parseCard(card.text)
    return { id: card.id, title: cardTitle(card.text), priceFrom: parsed.price, reviews: parsed.reviews, raw: card.text }
  })
}

/**
 * 展开淘宝 __ICE_APP_CONTEXT__.skuBase 的尺寸规格。
 * 有界遍历，避免对整个大对象无限递归。
 */
export function sizeItemsFromContext(context, { maxDepth = 7 } = {}) {
  const find = (node, key, depth) => {
    if (!node || typeof node !== 'object' || depth > maxDepth) return null
    if (node[key]) return node
    for (const k in node) {
      const hit = find(node[k], key, depth + 1)
      if (hit) return hit
    }
    return null
  }
  const holder = find(context, 'skuBase', 0)
  const base = holder?.skuBase
  if (!base || !Array.isArray(base.props) || !Array.isArray(base.skus)) return []
  const prop = base.props.find((p) => (p.values || []).some((v) => isSizeLike(v.name)))
  if (!prop) return []
  const out = []
  for (const value of prop.values || []) {
    if (!isSizeLike(value.name)) continue
    const sku = base.skus.find((k) => String(k.propPath).split(';').some((pp) => pp.endsWith(`:${value.vid}`)))
    out.push({ name: value.name, pid: prop.pid, vid: value.vid, skuId: sku?.skuId ?? null, size: parseSize(value.name) })
  }
  return out
}
