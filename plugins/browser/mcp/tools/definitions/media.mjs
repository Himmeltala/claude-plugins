/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\definitions\media.mjs
 * @Description: 截图、PDF 与 OCR 工具协议定义
 */

// 截图、PDF、原图保存与 OCR 工具的协议定义。

import { INSTANCE_ID_SCHEMA } from './common.mjs'

export function mediaDefinitions(media) {
  return [
    {
      name: 'browser_screenshot',
      description: '截图保存到本地路径；需要红框/文字标注时优先用 browser_screenshot_marked',
      inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, path: { type: 'string' }, fullPage: { type: 'boolean' } }, required: ['path'] },
      run: (inst, args) => media.screenshot(inst, args.path, args.fullPage),
    },
    {
      name: 'browser_screenshot_marked',
      description: '截图并在目标位置画红框、写文字标注；marks 支持 selector 或按可见文字定位',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          path: { type: 'string' },
          fullPage: { type: 'boolean' },
          format: { type: 'string', enum: ['png', 'jpeg'], description: '默认 png' },
          quality: { type: 'number' },
          numbered: { type: 'boolean', description: '自动加 ①②③ 编号，默认 true' },
          crop: { type: 'string', enum: ['marks'], description: '只截标记区域' },
          margin: { type: 'number', description: 'crop 时四周留白，默认 24' },
          marks: {
            type: 'array',
            items: {
              type: 'object',
              properties: {
                selector: { type: 'string' },
                text: { type: 'string', description: '按可见文字定位元素' },
                rect: {
                  type: 'object',
                  description: '文档坐标矩形，元素不好定位时使用',
                  properties: { x: { type: 'number' }, y: { type: 'number' }, w: { type: 'number' }, h: { type: 'number' } },
                  required: ['x', 'y', 'w', 'h'],
                },
                label: { type: 'string', description: '画在框旁的标注文字' },
                color: { type: 'string', description: '默认 #ff0000' },
                pad: { type: 'number', description: '框外扩像素，默认 4' },
                mask: { type: 'boolean', description: '遮罩打码（黑底+模糊）' },
              },
            },
          },
        },
        required: ['path', 'marks'],
      },
      run: (inst, args) => media.screenshotMarked(inst, args),
    },
    {
      name: 'browser_screenshot_element',
      description: '只截指定元素并存到本地路径；支持主页面，先滚入视野再按元素矩形裁剪',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          selector: { type: 'string' },
          path: { type: 'string' },
          format: { type: 'string', enum: ['png', 'jpeg'], description: '默认 png' },
          scale: { type: 'number', description: '输出放大倍数，默认 1；二维码等小元素可设 2 到 4' },
          deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
        },
        required: ['selector', 'path'],
      },
      run: (inst, args) => media.screenshotElement(inst, args),
    },
    {
      name: 'browser_save_image',
      description: '按原图尺寸保存 img 或 canvas 的内容，不改分辨率；适合二维码、验证码、图表，跨域图片可能失败',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          selector: { type: 'string' },
          path: { type: 'string' },
          deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
        },
        required: ['selector', 'path'],
      },
      run: (inst, args) => media.saveImage(inst, args),
    },
    {
      name: 'browser_pdf',
      description: '把当前页面打印为 PDF 并保存',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          path: { type: 'string' },
          landscape: { type: 'boolean' },
          printBackground: { type: 'boolean' },
          format: { type: 'string', description: '纸张尺寸，默认 A4' },
        },
        required: ['path'],
      },
      run: (inst, args) => media.pageToPdf(inst, args),
    },
    {
      name: 'browser_ocr',
      description: '截取指定元素后调用 tesseract 识别文字，一步拿到元素文本图与 OCR 结果',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          selector: { type: 'string' },
          deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
          path: { type: 'string', description: '截图保存路径，默认临时目录' },
          lang: { type: 'string', description: '默认 chi_sim+eng' },
          psm: { type: 'number' },
        },
        required: ['selector'],
      },
      run: (inst, args) => media.ocrElement(inst, args),
    },
    {
      name: 'browser_image_text',
      description: '用本机 tesseract 识别本地图片文字，返回纯文本；不需要浏览器实例，只出文字，不描述布局与图形',
      scope: 'global',
      queue: false,
      inputSchema: {
        type: 'object',
        properties: {
          path: { type: 'string', description: '本地图片路径' },
          lang: { type: 'string', description: '识别语言，默认 chi_sim+eng' },
          psm: { type: 'number', description: 'tesseract 页面分割模式，透传 --psm' },
        },
        required: ['path'],
      },
      run: (_inst, args) => media.imageText(args),
    },
  ]
}
