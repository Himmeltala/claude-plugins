/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\definitions\storage.mjs
 * @Description: 存储与 cookie 工具协议定义
 */

// 存储与 cookie 工具的协议定义。

import { DEFAULT_TIMEOUT_MS } from '../../core/config.mjs'
import { INSTANCE_ID_SCHEMA } from './common.mjs'

export function storageDefinitions(storage) {
  return [
    {
      name: 'browser_cookie',
      description: '读写本实例上下文的 cookie：list 支持按 name/domain 过滤，set 需要 name、value 与 domain 或 url，delete 按 name，clear 清空',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          action: { type: 'string', enum: ['list', 'set', 'delete', 'clear'], description: '默认 list' },
          name: { type: 'string' },
          value: { type: 'string' },
          domain: { type: 'string', description: '不传时从 url 取主机名' },
          path: { type: 'string', description: '默认 /' },
          url: { type: 'string' },
          secure: { type: 'boolean' },
          httpOnly: { type: 'boolean' },
          sameSite: { type: 'string', description: 'Strict、Lax 或 None' },
          expires: { type: 'number', description: 'Unix 秒级过期时间' },
        },
        required: ['action'],
      },
      run: (inst, args) => storage.cookieTool(inst, args),
    },
    {
      name: 'browser_set_storage',
      description: '写入 sessionStorage/localStorage（用于登录态注入）',
      inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, type: { type: 'string', enum: ['session', 'local'] }, key: { type: 'string' }, value: { type: 'string' } }, required: ['type', 'key', 'value'] },
      run: (inst, args) => storage.setStorage(inst, args),
    },
    {
      name: 'browser_save_storage',
      description: '把当前页面的 Cookie、localStorage、sessionStorage 保存为 JSON，供下次启动恢复登录态',
      inputSchema: { type: 'object', properties: { instanceId: INSTANCE_ID_SCHEMA, path: { type: 'string', description: '保存文件路径' } }, required: ['path'] },
      run: (inst, args) => storage.saveStorage(inst, args.path),
    },
    {
      name: 'browser_load_storage',
      description: '读取 browser_save_storage 的文件，恢复 Cookie 后打开原 URL，并写回 localStorage/sessionStorage',
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          path: { type: 'string', description: '保存文件路径' },
          url: { type: 'string', description: '覆盖保存时的 URL' },
          timeoutMs: { type: 'number', description: '导航超时毫秒，默认 30000' },
        },
        required: ['path'],
      },
      run: (inst, args) => storage.loadStorage(inst, args.path, args.url ?? null, args.timeoutMs ?? DEFAULT_TIMEOUT_MS),
    },
  ]
}
