/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\lib\ocr.mjs
 * @Description: 调用本机 tesseract 识别图片文字
 */

// 本地图片文字识别：调用 tesseract，参数走数组，不经 shell。

import { spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { OCR_TIMEOUT_MS, TESSERACT } from '../core/config.mjs'

export function imageText(args = {}) {
  if (!args.path) throw new Error('图片不存在：空路径')
  const target = path.resolve(args.path)
  if (!fs.existsSync(target)) throw new Error(`图片不存在：${target}`)
  const lang = args.lang || 'chi_sim+eng'
  const argv = [target, 'stdout', '-l', lang]
  if (args.psm !== undefined) argv.push('--psm', String(args.psm))
  return new Promise((resolve, reject) => {
    const child = spawn(TESSERACT, argv, { stdio: ['ignore', 'pipe', 'pipe'] })
    let out = ''
    let err = ''
    const timer = setTimeout(() => {
      child.kill('SIGKILL')
      reject(new Error(`OCR 超时（${OCR_TIMEOUT_MS}ms）`))
    }, OCR_TIMEOUT_MS)
    child.stdout.setEncoding('utf8')
    child.stderr.setEncoding('utf8')
    child.stdout.on('data', (chunk) => { out += chunk })
    child.stderr.on('data', (chunk) => { err += chunk })
    child.on('error', (e) => {
      clearTimeout(timer)
      if (e.code === 'ENOENT') reject(new Error('未安装 tesseract，先运行 sudo apt install tesseract-ocr tesseract-ocr-chi-sim'))
      else reject(e)
    })
    child.on('close', (code) => {
      clearTimeout(timer)
      if (code !== 0) return reject(new Error(err.trim() || `tesseract 退出码 ${code}`))
      const text = out.replace(/\r\n/g, '\n').trimEnd()
      resolve({ ok: true, path: target, lang, text, chars: text.length })
    })
  })
}
