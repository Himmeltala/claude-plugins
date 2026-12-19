/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\media.mjs
 * @Description: 截图、PDF、原图保存与元素 OCR
 */

// 截图、元素截图、标注截图、原图保存、PDF 与元素 OCR。

import fs from 'node:fs'
import fsp from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'

import { DEEP_FNS } from '../core/page-expr.mjs'
import { annotateMarks, planCrop } from '../lib/marks.mjs'
import { imageText } from '../lib/ocr.mjs'
import { sleep } from '../core/config.mjs'

// 页面内定位标记目标：矩形直接返回 null，否则按 selector 或可见文字找元素。
const MARK_PICK_EXPR = `(m) => {
    if (m.rect) return null
    if (m.selector) return document.querySelector(m.selector)
    if (!m.text) return null
    const vis = (e) => e.offsetParent !== null || getComputedStyle(e).position === 'fixed'
    const exact = [...document.querySelectorAll('body *')].filter(e => vis(e) && e.children.length === 0 && e.textContent.trim() === m.text)
    if (exact.length) return exact[0]
    const leaf = [...document.querySelectorAll('body *')].filter(e => vis(e) && e.children.length === 0 && e.textContent.includes(m.text))
    if (leaf.length) return leaf[0]
    const any = [...document.querySelectorAll('body *')].filter(e => vis(e) && e.textContent.includes(m.text))
    any.sort((a, b) => a.textContent.length - b.textContent.length)
    return any[0] || null
  }`

const PAPER_SIZES = {
  a4: [8.27, 11.69],
  a3: [11.69, 16.54],
  a5: [5.83, 8.27],
  letter: [8.5, 11],
  legal: [8.5, 14],
}

export function createMediaTools(manager) {
  async function screenshot(inst, filePath, fullPage = false) {
    const params = { format: 'jpeg', quality: 80, captureBeyondViewport: !!fullPage }
    const cap = await manager.cdp(inst, 'Page.captureScreenshot', params)
    await fsp.mkdir(path.dirname(filePath), { recursive: true })
    await fsp.writeFile(filePath, Buffer.from(cap.data, 'base64'))
    return { ok: true, path: filePath, bytes: fs.statSync(filePath).size }
  }

  async function scrollToFirstMark(inst, marks) {
    await manager.evalJs(inst, `(() => {
      const pick = ${MARK_PICK_EXPR}
      for (const m of ${JSON.stringify(marks)}) {
        const el = pick(m)
        if (el) { el.scrollIntoView({ block: 'center' }); break }
      }
      return 'ok'
    })()`)
  }

  // 度量标记在文档与视口中的坐标，返回纯数据。
  async function measureMarks(inst, marks) {
    return manager.evalJs(inst, `(() => {
      const pick = ${MARK_PICK_EXPR}
      return ${JSON.stringify(marks)}.map((m, i) => {
        let x, y, w, h
        if (m.rect) {
          x = Number(m.rect.x) + window.scrollX
          y = Number(m.rect.y) + window.scrollY
          w = Number(m.rect.w)
          h = Number(m.rect.h)
        } else {
          const el = pick(m)
          if (!el) return { found: false, index: i, label: m.label || m.text || '' }
          const r = el.getBoundingClientRect()
          x = r.x + window.scrollX
          y = r.y + window.scrollY
          w = r.width
          h = r.height
        }
        const vx = x - window.scrollX
        const vy = y - window.scrollY
        return {
          found: true, index: i, dx: x, dy: y, vx, vy, w, h,
          label: m.label || '', color: m.color || '#ff0000',
          pad: m.pad == null ? 4 : Number(m.pad), mask: !!m.mask,
        }
      })
    })()`)
  }

  // 把度量结果渲染成页面上的标注层，截图后移除。
  async function renderMarkLayer(inst, raw, useDocCoords) {
    await manager.evalJs(inst, `(() => {
      document.getElementById('__mcp_mark_layer')?.remove()
      const doc = ${useDocCoords}
      const boxes = ${JSON.stringify(raw)}
      const layer = document.createElement('div')
      layer.id = '__mcp_mark_layer'
      layer.style.cssText = 'position:' + (doc ? 'absolute' : 'fixed') + ';left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none'
      for (const b of boxes) {
        if (!b.found) continue
        const x = doc ? b.dx : b.vx
        const y = doc ? b.dy : b.vy
        const box = document.createElement('div')
        const fill = b.mask ? 'background:rgba(0,0,0,.9);backdrop-filter:blur(6px);' : ''
        box.style.cssText = 'position:absolute;box-sizing:border-box;' + fill +
          'border:4px solid ' + b.color + ';' +
          'left:' + (x - b.pad) + 'px;top:' + (y - b.pad) + 'px;' +
          'width:' + (b.w + b.pad * 2) + 'px;height:' + (b.h + b.pad * 2) + 'px'
        layer.appendChild(box)
        if (b.display) {
          const tag = document.createElement('div')
          tag.textContent = b.display
          const below = y < 34
          tag.style.cssText = 'position:absolute;width:max-content;max-width:520px;white-space:normal;background:#fff;color:' + b.color + ';' +
            'border:2px solid ' + b.color + ';padding:2px 6px;border-radius:3px;' +
            'font:16px/22px "Noto Sans CJK SC","Microsoft YaHei",sans-serif;' +
            'left:' + (x - b.pad) + 'px;top:' + (below ? y + b.h + b.pad + 6 : (y - 34)) + 'px'
          layer.appendChild(tag)
        }
      }
      document.documentElement.appendChild(layer)
      return 'ok'
    })()`)
  }

  // 截图并给目标位置加框、编号和文字；支持元素、文字、矩形区域、打码与裁剪。
  async function screenshotMarked(inst, args = {}) {
    if (inst.activeFrame) throw new Error('标记截图只支持主页面，先 browser_frame main')
    const filePath = args.path
    const marks = Array.isArray(args.marks) ? args.marks : []
    const fullPage = !!args.fullPage
    const crop = args.crop === 'marks'
    const margin = args.margin == null ? 24 : Number(args.margin)
    const numbered = args.numbered !== false
    if (!filePath) throw new Error('path 不能为空')
    if (!marks.length) throw new Error('marks 不能为空')

    if (!fullPage && !crop) {
      await scrollToFirstMark(inst, marks)
      await sleep(300)
    }

    const raw = await measureMarks(inst, marks)
    const { found, legend } = annotateMarks(raw, numbered)
    const useDocCoords = fullPage || crop

    await renderMarkLayer(inst, raw, useDocCoords)

    const params = {
      format: args.format || 'png',
      captureBeyondViewport: useDocCoords,
    }
    if (params.format === 'jpeg') params.quality = args.quality ?? 80
    if (crop) {
      if (!found.length) throw new Error('没有可用标记，无法按 marks 裁剪')
      params.clip = planCrop(found, margin)
    }

    try {
      const cap = await manager.cdp(inst, 'Page.captureScreenshot', params)
      await fsp.mkdir(path.dirname(filePath), { recursive: true })
      await fsp.writeFile(filePath, Buffer.from(cap.data, 'base64'))
    } finally {
      await manager.evalJs(inst, `document.getElementById('__mcp_mark_layer')?.remove()`)
    }
    return { ok: true, path: filePath, bytes: fs.statSync(filePath).size, crop: params.clip || null, legend, marks: raw }
  }

  async function screenshotElement(inst, args = {}) {
    if (inst.activeFrame) throw new Error('元素截图只支持主页面，先 browser_frame main')
    if (!args.selector) throw new Error('selector 不能为空')
    if (!args.path) throw new Error('path 不能为空')
    const rect = await manager.evalJs(inst, `(() => {
      ${args.deep ? DEEP_FNS : ''}
      const el = ${args.deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)});
      if (!el) return null;
      el.scrollIntoView({ block: 'center' });
      const r = el.getBoundingClientRect();
      return { x: r.x + scrollX, y: r.y + scrollY, width: r.width, height: r.height };
    })()`)
    if (!rect) throw new Error('元素不存在：' + args.selector)
    const scale = Number(args.scale) > 0 ? Number(args.scale) : 1
    const params = {
      format: args.format === 'jpeg' ? 'jpeg' : 'png',
      clip: { x: rect.x, y: rect.y, width: Math.max(1, rect.width), height: Math.max(1, rect.height), scale },
      captureBeyondViewport: true,
    }
    if (params.format === 'jpeg') params.quality = 80
    const cap = await manager.cdp(inst, 'Page.captureScreenshot', params)
    const target = path.resolve(args.path)
    await fsp.mkdir(path.dirname(target), { recursive: true })
    await fsp.writeFile(target, Buffer.from(cap.data, 'base64'))
    return { ok: true, path: target, bytes: fs.statSync(target).size, rect }
  }

  async function saveImage(inst, args = {}) {
    if (!args.selector) throw new Error('selector 不能为空')
    if (!args.path) throw new Error('path 不能为空')
    const info = await manager.evalJs(inst, `(async () => {
      ${args.deep ? DEEP_FNS : ''}
      const el = ${args.deep ? 'deepQuery' : 'document.querySelector'}(${JSON.stringify(args.selector)});
      if (!el) return { code: 'NOT_FOUND', ok: false };
      const toBase64 = (buffer) => {
        const bytes = new Uint8Array(buffer);
        let bin = '';
        for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
        return btoa(bin);
      };
      if (el.tagName === 'CANVAS') {
        const data = el.toDataURL('image/png');
        return { code: 'SAVED', ok: true, mime: 'image/png', data: data.slice(data.indexOf(',') + 1), width: el.width, height: el.height };
      }
      if (el.tagName !== 'IMG') return { code: 'NOT_IMAGE', ok: false, hint: '只支持 img 与 canvas' };
      const src = el.currentSrc || el.src || '';
      const size = { width: el.naturalWidth || 0, height: el.naturalHeight || 0 };
      if (src.startsWith('data:')) {
        const comma = src.indexOf(',');
        const meta = src.slice(5, comma);
        const mime = meta.split(';')[0] || 'application/octet-stream';
        return { code: 'SAVED', ok: true, mime, data: src.slice(comma + 1), ...size };
      }
      try {
        const resp = await fetch(src, { credentials: 'include' });
        if (!resp.ok) return { code: 'FETCH_FAILED', ok: false, status: resp.status };
        const mime = resp.headers.get('content-type') || 'application/octet-stream';
        return { code: 'SAVED', ok: true, mime, data: toBase64(await resp.arrayBuffer()), ...size };
      } catch (err) {
        return { code: 'FETCH_FAILED', ok: false, message: String(err && err.message || err) };
      }
    })()`)
    if (!info.ok) {
      if (info.code === 'NOT_FOUND') throw new Error('元素不存在：' + args.selector)
      if (info.code === 'NOT_IMAGE') throw new Error(info.hint)
      throw new Error('图片读取失败，可能跨域；可改用 browser_screenshot_element 的 scale 放大截图' + (info.status ? `（HTTP ${info.status}）` : ''))
    }
    const target = path.resolve(args.path)
    await fsp.mkdir(path.dirname(target), { recursive: true })
    await fsp.writeFile(target, Buffer.from(info.data, 'base64'))
    return { ok: true, path: target, bytes: fs.statSync(target).size, width: info.width, height: info.height, mime: info.mime }
  }

  async function pageToPdf(inst, args = {}) {
    if (!args.path) throw new Error('path 不能为空')
    const [paperWidth, paperHeight] = PAPER_SIZES[(args.format || 'A4').toLowerCase()] || PAPER_SIZES.a4
    const { data } = await manager.cdp(inst, 'Page.printToPDF', {
      paperWidth,
      paperHeight,
      landscape: !!args.landscape,
      printBackground: !!args.printBackground,
    })
    const target = path.resolve(args.path)
    await fsp.mkdir(path.dirname(target), { recursive: true })
    await fsp.writeFile(target, Buffer.from(data, 'base64'))
    return { ok: true, path: target, bytes: fs.statSync(target).size }
  }

  async function ocrElement(inst, args = {}) {
    if (!args.selector) throw new Error('selector 不能为空')
    const target = args.path || path.join(os.tmpdir(), `claude-ocr-${Date.now()}.png`)
    const shot = await screenshotElement(inst, { selector: args.selector, deep: !!args.deep, path: target })
    const ocr = await imageText({ path: shot.path, lang: args.lang, psm: args.psm })
    return { ok: true, path: shot.path, rect: shot.rect, text: ocr.text, chars: ocr.chars, lang: ocr.lang }
  }

  return { screenshot, screenshotMarked, screenshotElement, saveImage, pageToPdf, ocrElement, imageText }
}
