// 接口层：站点无关的命令驱动。站点、操作都由注册表提供，这里不出现任何站点名。

import fs from 'node:fs'
import process from 'node:process'
import { resolvePort } from './cdp.mjs'
import { CaptchaError, LoginRequiredError } from './errors.mjs'

export const EXIT = { ok: 0, error: 1, args: 2, captcha: 3, login: 4 }

export class UsageError extends Error {
  constructor(message) {
    super(message)
    this.code = 'args'
  }
}

export function exitCodeFor(error) {
  if (error instanceof CaptchaError) return EXIT.captcha
  if (error instanceof LoginRequiredError) return EXIT.login
  if (error instanceof UsageError || error.code === 'args' || error.code === 'env') return EXIT.args
  return EXIT.error
}

function parseCli(argv) {
  const positional = []
  const opts = { json: null, argsFile: null, pretty: false, port: null, help: false }
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i]
    if (arg === '--pretty') opts.pretty = true
    else if (arg === '--json') opts.json = argv[++i]
    else if (arg === '--args-file') opts.argsFile = argv[++i]
    else if (arg === '--port') opts.port = argv[++i]
    else if (arg === '--help' || arg === '-h') opts.help = true
    else if (arg.startsWith('-')) throw new UsageError(`未知参数：${arg}`)
    else positional.push(arg)
  }
  return { positional, opts }
}

function parseJson(raw, source) {
  try {
    const value = JSON.parse(raw)
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('必须是 JSON 对象')
    return value
  } catch (e) {
    throw new UsageError(`${source} 不是合法 JSON 对象：${e.message}`)
  }
}

async function readArgs(opts, stdin = process.stdin) {
  if (opts.json != null) return parseJson(opts.json, '--json')
  if (opts.argsFile) {
    try { return JSON.parse(fs.readFileSync(opts.argsFile, 'utf8')) } catch (e) { throw new UsageError(`参数文件读取失败：${e.message}`) }
  }
  if (!stdin.isTTY) {
    let raw = ''
    for await (const chunk of stdin) raw += chunk
    if (raw.trim()) return parseJson(raw, 'stdin')
  }
  return {}
}

const HELP = `用法：
  site.mjs list
  site.mjs <站点> <操作> [--json '<JSON>'] [--args-file <文件>] [--port 9444] [--pretty]

每个站点自己声明可用操作，运行 list 查看。参数不传时从 stdin 读 JSON 对象。
成功输出 JSON；失败输出 {"error":...} 到 stderr。
退出码：0 成功，1 执行错误，2 参数/环境错误，3 需要人机验证，4 登录失效。`

function siteSummary(sites) {
  return [...sites.values()].map((s) => ({
    name: s.name,
    label: s.label,
    operations: Object.entries(s.operations).map(([name, op]) => ({ name, description: op.description })),
  }))
}

/**
 * 执行一条站点命令。sites 为 Map<name, site descriptor>，测试可注入假站点。
 * site descriptor: { name, label, operations: { [name]: { description, run(args, ctx) } }, createContext({ port, delayMs }) }
 */
export async function runSiteCli(argv, {
  sites,
  write = (text) => process.stdout.write(text + '\n'),
  writeErr = (text) => process.stderr.write(text + '\n'),
  stdin = process.stdin,
  portResolver = resolvePort,
} = {}) {
  try {
    const { positional, opts } = parseCli(argv)
    if (opts.help || positional[0] === 'help') { write(HELP); return EXIT.ok }
    if (positional[0] === 'list') {
      write(JSON.stringify({ sites: siteSummary(sites) }, null, opts.pretty ? 2 : 0))
      return EXIT.ok
    }
    const [siteName, operationName] = positional
    if (!siteName || !operationName) throw new UsageError('需要站点名与操作名，先运行 list 查看')
    const site = sites.get(siteName)
    if (!site) throw new UsageError(`未知站点：${siteName}（已注册：${[...sites.keys()].join(', ') || '无'}）`)
    const operation = site.operations[operationName]
    if (!operation) throw new UsageError(`站点 ${siteName} 没有操作：${operationName}（可用：${Object.keys(site.operations).join(', ')}）`)

    const args = await readArgs(opts, stdin)
    const port = portResolver(opts.port ?? args.port)
    const ctx = await site.createContext({ port, delayMs: Number(args.delayMs) || 1500 })
    try {
      const result = await operation.run(args, ctx)
      write(JSON.stringify(result, null, opts.pretty ? 2 : 0))
      return EXIT.ok
    } finally {
      await ctx.close?.()
    }
  } catch (error) {
    writeErr(JSON.stringify({ error: error.message, code: error.code || 'error' }))
    return exitCodeFor(error)
  }
}
