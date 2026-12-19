/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\definitions\navigation.mjs
 * @Description: 导航、等待、页签与 iframe 工具协议定义
 */

// 导航、等待、按键、页签与 iframe 工具的协议定义。

import { DEFAULT_TIMEOUT_MS, DEFAULT_WAIT_MS } from '../../core/config.mjs'
import { INSTANCE_ID_SCHEMA } from './common.mjs'

export function navigationDefinitions({ nav, tabs, frames }) {
  return [
    {
      name: 'browser_navigate',
      description: '打开 URL，可等待指定文本出现；慢页面超时后停止加载并返回 timedOut',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          url: { type: 'string' },
          waitMs: { type: 'number', description: '导航后固定等待毫秒，默认 2000' },
          readyText: { type: 'string' },
          timeoutMs: { type: 'number', description: '导航超时毫秒，超时后停止加载，默认 30000' },
        },
        required: ['url'],
      },
      run: (inst, args) => nav.navigate(inst, args.url, args.waitMs ?? DEFAULT_WAIT_MS, args.readyText, args.timeoutMs ?? DEFAULT_TIMEOUT_MS),
    },
    {
      name: 'browser_wait_for',
      description: '等待文字出现或消失、元素存在或不存在、元素可见或隐藏',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          text: { type: 'string', description: '等待这段文字出现' },
          textGone: { type: 'string', description: '等待这段文字消失' },
          selector: { type: 'string' },
          state: { type: 'string', enum: ['attached', 'detached', 'visible', 'hidden'], description: '配合 selector：存在、不存在、可见、隐藏' },
          deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
          timeoutMs: { type: 'number' },
        },
      },
      run: async (inst, args) => {
        let found
        if (args.textGone) found = await nav.waitForTextGone(inst, args.textGone, args.timeoutMs ?? DEFAULT_TIMEOUT_MS, !!args.deep)
        else if (args.selector && args.state) found = await nav.waitForState(inst, args.selector, args.state, args.timeoutMs ?? DEFAULT_TIMEOUT_MS, !!args.deep)
        else if (args.selector) found = await nav.waitForState(inst, args.selector, 'attached', args.timeoutMs ?? DEFAULT_TIMEOUT_MS, !!args.deep)
        else if (args.text) found = await nav.waitForText(inst, args.text, args.timeoutMs ?? DEFAULT_TIMEOUT_MS, !!args.deep)
        else throw new Error('需要 text、textGone 或 selector')
        return { found, ok: found, ...(args.state ? { state: args.state } : {}) }
      },
    },
    {
      name: 'browser_wait_for_response',
      description: '等待某个接口响应；可按 URL 子串与状态码匹配，调用前已到达的响应也能命中，超时报错并列出最近响应',
      queue: false,
      needsTarget: false,
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          urlContains: { type: 'string', description: 'URL 子串' },
          status: { type: 'number', description: 'HTTP 状态码，精确匹配' },
          timeoutMs: { type: 'number', description: '默认 30000' },
        },
      },
      run: (inst, args) => nav.waitForResponse(inst, args),
    },
    {
      name: 'browser_scroll',
      description: '滚动：坐标或元素滚入视野',
      inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, x: { type: 'number' }, y: { type: 'number' }, selector: { type: 'string' }, deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' } } },
      run: (inst, args) => nav.scroll(inst, args),
    },
    {
      name: 'browser_key',
      description: '发送按键或组合键，如 Ctrl+A、Shift+Tab、Escape、ArrowDown；可先聚焦指定元素',
      inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, key: { type: 'string' }, selector: { type: 'string' }, deep: { type: 'boolean', description: '穿透 Shadow DOM 聚焦' }, text: { type: 'string', description: '覆盖可打印键写入的文字' } }, required: ['key'] },
      run: (inst, args) => nav.pressKey(inst, args),
    },
    {
      name: 'browser_next_page',
      description: '点击分页“下一页”：按 aria-label、title、文字与常见分页类名查找',
      inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA } },
      run: (inst) => nav.nextPage(inst),
    },
    {
      name: 'browser_new_page',
      description: '在本实例新建标签页，默认立即切换过去；用于摆脱弹窗拦截或并行多页',
      needsTarget: false,
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          url: { type: 'string', description: '默认 about:blank' },
          switch: { type: 'boolean', description: '是否切换为当前页面，默认 true' },
        },
      },
      run: (inst, args) => tabs.newPage(inst, args),
    },
    {
      name: 'browser_target',
      description: '列出页面标签或切换到指定标签（页面新开标签后使用）',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          action: { type: 'string', enum: ['list', 'attach', 'close', 'closeOthers'] },
          targetId: { type: 'string' },
          latest: { type: 'boolean', description: 'attach 时切到最新页签' },
          urlContains: { type: 'string', description: 'attach 时按 URL 子串选择' },
        },
        required: ['action'],
      },
      run: (inst, args) => tabs.targetTool(inst, args),
    },
    {
      name: 'browser_frame',
      description: '列出、进入或退出 iframe：同源用执行上下文，跨域用独立会话；进入后文本、点击、输入等 JS 工具自动作用于该 frame',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          action: { type: 'string', enum: ['list', 'attach', 'main'], description: 'list 列出，attach 进入指定 frame，main 回主页面' },
          frameId: { type: 'string', description: 'attach 时的 frame 标识，取自 list' },
        },
        required: ['action'],
      },
      run: async (inst, args) => {
        if (args.action === 'list') return frames.list(inst)
        if (args.action === 'attach') return frames.attach(inst, args.frameId)
        if (args.action === 'main') return frames.main(inst)
        throw new Error('action 需要 list、attach 或 main')
      },
    },
  ]
}
