/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\definitions\interaction.mjs
 * @Description: 交互类工具协议定义
 */

// 点击、输入、下拉、悬停与上传工具的协议定义。

import { INSTANCE_ID_SCHEMA } from './common.mjs'

export function interactionDefinitions(interaction) {
  return [
    {
      name: 'browser_click',
      description: '点击元素：按 selector、按可见文字或按坐标',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          selector: { type: 'string' },
          text: { type: 'string' },
          tags: { type: 'string' },
          x: { type: 'number' },
          y: { type: 'number' },
          deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
          trusted: { type: 'boolean', description: '用真实鼠标点击，可触发新页签；target="_blank" 链接自动使用' },
          index: { type: 'number', description: '多个候选时选第几个，从 0 开始' },
          switchNewTab: { type: 'boolean', description: '点击打开新页签后自动切换过去' },
          expectText: { type: 'string', description: '点击后等待页面出现该文字' },
          expectSelector: { type: 'string', description: '点击后等待该选择器出现' },
          expectTimeoutMs: { type: 'number', description: '操作后等待超时，默认 5000' },
        },
      },
      run: (inst, args) => interaction.click(inst, args),
    },
    {
      name: 'browser_type',
      description: '向输入框写入文本（触发 input/change）',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          selector: { type: 'string' },
          text: { type: 'string' },
          clear: { type: 'boolean' },
          enter: { type: 'boolean' },
          deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' },
          expectText: { type: 'string', description: '输入后等待页面出现该文字' },
          expectSelector: { type: 'string', description: '输入后等待该选择器出现' },
          expectTimeoutMs: { type: 'number', description: '操作后等待超时，默认 5000' },
        },
        required: ['selector', 'text'],
      },
      run: (inst, args) => interaction.typeText(inst, args),
    },
    {
      name: 'browser_select',
      description: '选择下拉选项：支持原生 select 与自定义下拉，按字段标签与选项文字定位',
      inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, labelText: { type: 'string' }, optionText: { type: 'string' }, selector: { type: 'string' }, deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' } }, required: ['labelText', 'optionText'] },
      run: (inst, args) => interaction.selectOption(inst, args.labelText, args.optionText, args.selector, !!args.deep),
    },
    {
      name: 'browser_hover',
      description: '悬停元素：按 selector、可见文字或坐标；iframe 内退化为派发鼠标事件，CSS :hover 菜单可能不生效',
      inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, selector: { type: 'string' }, text: { type: 'string' }, tags: { type: 'string' }, x: { type: 'number' }, y: { type: 'number' } } },
      run: (inst, args) => interaction.hover(inst, args),
    },
    {
      name: 'browser_upload',
      description: '给 input[type=file] 设置本地文件',
      inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, selector: { type: 'string' }, filePath: { type: 'string' }, deep: { type: 'boolean', description: '穿透 Shadow DOM 查找' } }, required: ['selector', 'filePath'] },
      run: (inst, args) => interaction.uploadFile(inst, args.selector, args.filePath, !!args.deep),
    },
  ]
}
