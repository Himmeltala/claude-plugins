/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\definitions\runtime.mjs
 * @Description: 下载与弹窗工具协议定义
 */

// 下载与弹窗工具的协议定义。

import { INSTANCE_ID_SCHEMA } from './common.mjs'

export function runtimeDefinitions(runtime) {
  return [
    {
      name: 'browser_downloads',
      description: '查看本实例触发的下载列表，含文件名、状态与落盘路径',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          action: { type: 'string', enum: ['list', 'clear'], description: '默认 list' },
        },
      },
      run: (inst, args) => runtime.downloads(inst, args),
    },
    {
      name: 'browser_wait_download',
      description: '等待下载完成并返回文件路径；可指定文件名，超时报错并列出当前下载',
      queue: false,
      needsTarget: false,
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          filename: { type: 'string', description: '按建议文件名精确匹配' },
          timeoutMs: { type: 'number', description: '默认 30000' },
        },
      },
      run: (inst, args) => runtime.waitDownload(inst, args),
    },
    {
      name: 'browser_dialog',
      description: '设置弹窗处理策略（默认接受）并查看历史：alert、confirm、prompt、beforeunload',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          action: { type: 'string', enum: ['accept', 'dismiss', 'list', 'clear'], description: 'accept/dismiss 设置策略，list 查看，clear 清空历史' },
          promptText: { type: 'string', description: 'prompt 弹窗接受时填入的文字' },
        },
        required: ['action'],
      },
      run: (inst, args) => runtime.dialog(inst, args),
    },
  ]
}
