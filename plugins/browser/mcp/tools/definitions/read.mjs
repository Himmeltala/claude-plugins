/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\definitions\read.mjs
 * @Description: 页面读取类工具协议定义
 */

// 页面读取类工具的协议定义。

import { INSTANCE_ID_SCHEMA } from './common.mjs'

export function readDefinitions(read) {
  return [
    {
      name: 'browser_text',
      description: '读取页面或指定元素的 innerText',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          selector: { type: 'string' },
          deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
          maxChars: { type: 'number', description: '最大返回字符数，默认 20000，0 不截断' },
        },
      },
      run: (inst, args) => read.text(inst, args),
    },
    {
      name: 'browser_eval',
      description: '在页面执行 JS 并返回结果；结果过大时截断，返回 preview',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          expression: { type: 'string' },
          maxChars: { type: 'number', description: '返回文本最大字符数，默认 20000，0 表示不截断' },
        },
        required: ['expression'],
      },
      run: (inst, args) => read.evaluate(inst, args),
    },
    {
      name: 'browser_find',
      description: '按选择器列出候选元素摘要：标签、文本、链接、class、可见性与矩形；支持穿透 Shadow DOM',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          selector: { type: 'string' },
          deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
          limit: { type: 'number', description: '最多返回多少个，默认 20' },
        },
        required: ['selector'],
      },
      run: (inst, args) => read.findElements(inst, args),
    },
    {
      name: 'browser_console',
      description: '读取或清空当前实例的控制台输出、未捕获异常与资源加载失败记录（最多保留 200 条）',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          action: { type: 'string', enum: ['list', 'clear'], description: '默认 list' },
          limit: { type: 'number', description: '返回最近多少条，默认 50' },
        },
      },
      run: (inst, args) => read.consoleLog(inst, args),
    },
  ]
}
