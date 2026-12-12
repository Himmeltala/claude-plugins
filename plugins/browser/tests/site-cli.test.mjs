import test from 'node:test'
import assert from 'node:assert/strict'
import { runSiteCli } from '../cli/lib/site-cli.mjs'
import { CaptchaError } from '../cli/lib/errors.mjs'
import { sites as registeredSites } from '../cli/sites/index.mjs'

function harness(operations = {}) {
  const output = []
  const errors = []
  const closed = []
  const site = {
    name: 'demo',
    label: '示例站',
    operations: {
      echo: { description: '回显参数', run: async (args) => ({ args }) },
      blocked: { description: '抛验证错误', run: async () => { throw new CaptchaError('need verify') } },
      ...operations,
    },
    async createContext() {
      return { close: () => closed.push(true) }
    },
  }
  return {
    output,
    errors,
    closed,
    sites: new Map([['demo', site]]),
  }
}

const opts = (h) => ({
  sites: h.sites,
  write: (text) => h.output.push(text),
  writeErr: (text) => h.errors.push(text),
  stdin: { isTTY: true },
  portResolver: () => 9444,
})

test('list 输出站点与操作', async () => {
  const h = harness()
  assert.equal(await runSiteCli(['list'], opts(h)), 0)
  const data = JSON.parse(h.output[0])
  assert.equal(data.sites[0].name, 'demo')
  assert.deepEqual(data.sites[0].operations.map((o) => o.name), ['echo', 'blocked'])
})

test('按站点分发操作并关闭上下文', async () => {
  const h = harness()
  assert.equal(await runSiteCli(['demo', 'echo', '--json', '{"x":1}'], opts(h)), 0)
  assert.deepEqual(JSON.parse(h.output[0]), { args: { x: 1 } })
  assert.equal(h.closed.length, 1)
})

test('未知操作退出码 2', async () => {
  const h = harness()
  assert.equal(await runSiteCli(['demo', 'nope'], opts(h)), 2)
  assert.match(h.errors[0], /没有操作/)
})

test('捕获验证错误映射退出码 3 且仍关闭上下文', async () => {
  const h = harness()
  assert.equal(await runSiteCli(['demo', 'blocked'], opts(h)), 3)
  assert.match(h.errors[0], /need verify/)
  assert.equal(h.closed.length, 1)
})

test('真实注册表包含淘宝及其操作', () => {
  const taobao = registeredSites.get('taobao')
  assert.ok(taobao)
  assert.deepEqual(Object.keys(taobao.operations), ['status', 'search', 'item'])
})
