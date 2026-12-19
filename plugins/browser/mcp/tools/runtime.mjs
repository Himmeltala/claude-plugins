/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\runtime.mjs
 * @Description: 下载等待与弹窗策略
 */

// 下载等待与弹窗策略。

import { sleep } from '../core/config.mjs'

export function createRuntimeTools(manager) {
  async function waitDownload(inst, args = {}) {
    const filename = args.filename
    const timeoutMs = args.timeoutMs ?? 30000
    const end = Date.now() + timeoutMs
    while (Date.now() < end) {
      if (inst.closed) throw new Error('实例已关闭')
      // 取最新一条已落盘记录，同名文件重复下载不会返回旧路径。
      for (let i = inst.downloads.length - 1; i >= 0; i--) {
        const d = inst.downloads[i]
        if (d.state === 'completed' && d.path && (!filename || d.filename === filename)) {
          return { ok: true, path: d.path, filename: d.filename, bytes: d.bytes }
        }
      }
      await sleep(200)
    }
    const current = inst.downloads.map((d) => `${d.filename}:${d.state}`).join('、') || '无'
    throw new Error(`等待下载超时：${filename || '任意文件'}（当前：${current}）`)
  }

  function downloads(inst, args = {}) {
    if (args.action === 'clear') {
      manager.clearDownloads(inst)
      return { ok: true, cleared: true }
    }
    return { ok: true, downloads: inst.downloads }
  }

  function dialog(inst, args = {}) {
    const action = args.action || 'list'
    if (action === 'accept' || action === 'dismiss') {
      inst.dialogPolicy = { accept: action === 'accept', promptText: args.promptText ?? null }
      return { ok: true, policy: inst.dialogPolicy }
    }
    if (action === 'clear') {
      inst.dialogs.length = 0
      return { ok: true, cleared: true }
    }
    return { ok: true, policy: inst.dialogPolicy, dialogs: inst.dialogs }
  }

  return { waitDownload, downloads, dialog }
}
