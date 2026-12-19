/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\index.mjs
 * @Description: 工具模块装配与实例分发
 */

// 工具装配：把各能力模块与协议定义组装成注册表与分发函数。

import { resolveInstanceId } from '../core/config.mjs'
import { createNavigationTools } from './navigation.mjs'
import { createTabTools } from './tabs.mjs'
import { createFrameTools } from './frames.mjs'
import { createInteractionTools } from './interaction.mjs'
import { createReadTools } from './read.mjs'
import { createStorageTools } from './storage.mjs'
import { createMediaTools } from './media.mjs'
import { createRuntimeTools } from './runtime.mjs'
import { createLifecycleTools } from './lifecycle.mjs'
import { lifecycleDefinitions } from './definitions/lifecycle.mjs'
import { navigationDefinitions } from './definitions/navigation.mjs'
import { interactionDefinitions } from './definitions/interaction.mjs'
import { readDefinitions } from './definitions/read.mjs'
import { storageDefinitions } from './definitions/storage.mjs'
import { mediaDefinitions } from './definitions/media.mjs'
import { runtimeDefinitions } from './definitions/runtime.mjs'

const REGISTRY_DEFAULTS = { scope: 'instance', queue: true, needsTarget: true }

export function createToolRegistry(manager) {
  const nav = createNavigationTools(manager)
  const tabs = createTabTools(manager)
  const frames = createFrameTools(manager)
  const interaction = createInteractionTools(manager, { tabs, nav })
  const read = createReadTools(manager)
  const storage = createStorageTools(manager, { nav })
  const media = createMediaTools(manager)
  const runtime = createRuntimeTools(manager)
  const lifecycle = createLifecycleTools(manager, { storage })

  const entries = [
    ...lifecycleDefinitions(lifecycle),
    ...navigationDefinitions({ nav, tabs, frames }),
    ...interactionDefinitions(interaction),
    ...readDefinitions(read),
    ...storageDefinitions(storage),
    ...mediaDefinitions(media),
    ...runtimeDefinitions(runtime),
  ].map((tool) => ({ ...REGISTRY_DEFAULTS, ...tool }))

  const tools = entries.map(({ name, description, inputSchema }) => ({ name, description, inputSchema }))
  const toolByName = new Map(entries.map((tool) => [tool.name, tool]))

  // 全局工具不碰实例；实例工具按实例排队，queue=false 等待类工具直接执行，关闭才能立即取消在途调用。
  async function callTool(name, args = {}) {
    const tool = toolByName.get(name)
    if (!tool) throw new Error('未知工具：' + name)
    if (tool.scope === 'global') return tool.run(null, args)
    const id = resolveInstanceId(manager.instanceIds(), args.instanceId)
    const inst = manager.getInstance(id)
    if (!inst || inst.closed) throw new Error('实例已关闭')
    if (tool.needsTarget && !inst.targetId) throw new Error('实例没有可用页面，先调用 browser_new_page')
    if (!tool.queue) return tool.run(inst, args)
    const result = inst.queue.then(() => tool.run(inst, args))
    inst.queue = result.catch(() => {})
    return result
  }

  return { registry: entries, tools, callTool }
}
