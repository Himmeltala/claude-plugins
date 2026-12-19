/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\tabs.mjs
 * @Description: 页签列表、新建、切换与关闭
 */

// 页签管理与切换，负责实例当前 target/session 的迁移。

import { sleep } from '../core/config.mjs'

export function createTabTools(manager) {
  async function pageTargets(inst) {
    const { targetInfos } = await manager.send('Target.getTargets', {}, null, inst.id)
    return targetInfos.filter((t) => t.type === 'page' && t.browserContextId === inst.contextId)
  }

  async function pageTargetIds(inst) {
    return (await pageTargets(inst)).map((t) => t.targetId)
  }

  async function listTargets(inst) {
    const targets = await pageTargets(inst)
    return targets.map((t) => ({ targetId: t.targetId, url: t.url, title: t.title, current: t.targetId === inst.targetId }))
  }

  async function attachTarget(inst, id) {
    if (!id) throw new Error('attach 需要 targetId')
    if (id === inst.targetId) return { ok: true, targetId: id, unchanged: true }
    const { targetInfos } = await manager.send('Target.getTargets', {}, null, inst.id)
    if (!targetInfos.some((t) => t.targetId === id && t.type === 'page' && t.browserContextId === inst.contextId)) {
      throw new Error('目标不存在或不是本实例的页面：' + id)
    }
    const oldSid = inst.sessionId
    inst.activeFrame = null
    for (const sid of [...inst.frameSessions.keys()]) await manager.detachFrameSession(inst, sid)
    inst.contexts.clear()
    manager.unbindSession(oldSid)
    const attached = await manager.send('Target.attachToTarget', { targetId: id, flatten: true }, null, inst.id)
    inst.sessionId = attached.sessionId
    inst.targetId = id
    manager.bindSession(inst, inst.sessionId)
    await manager.enableDomains(inst)
    await manager.refreshFrameTree(inst)
    // 新会话就绪后再释放旧会话，避免中途失败后无可用会话。
    if (oldSid && oldSid !== inst.sessionId) {
      try { await manager.send('Target.detachFromTarget', { sessionId: oldSid }, null, inst.id) } catch {}
    }
    return { ok: true, targetId: id }
  }

  // 新建页签后等文档可读，避免紧接着的 eval 拿到空页面。
  async function waitDocumentReady(inst, timeoutMs = 5000) {
    const end = Date.now() + timeoutMs
    while (Date.now() < end) {
      try {
        if (await manager.evalJs(inst, 'document.readyState === "complete" && !!document.body')) return true
      } catch {}
      await sleep(100)
    }
    return false
  }

  async function newPage(inst, args = {}) {
    const url = args.url || 'about:blank'
    const { targetId } = await manager.send('Target.createTarget', { url, browserContextId: inst.contextId }, null, inst.id)
    if (args.switch !== false) {
      await attachTarget(inst, targetId)
      await waitDocumentReady(inst)
    }
    return { ok: true, targetId, url, switched: args.switch !== false }
  }

  async function closePage(inst, targetId) {
    await manager.send('Target.closeTarget', { targetId }, null, inst.id)
    if (targetId !== inst.targetId) return { ok: true, targetId }
    const rest = await pageTargetIds(inst)
    if (rest.length) {
      await attachTarget(inst, rest[0])
      return { ok: true, targetId, switchedTo: rest[0] }
    }
    for (const sid of [...inst.frameSessions.keys()]) await manager.detachFrameSession(inst, sid)
    manager.unbindSession(inst.sessionId)
    inst.sessionId = null
    inst.targetId = null
    inst.activeFrame = null
    return { ok: true, targetId, remaining: 0 }
  }

  async function targetTool(inst, args = {}) {
    const action = args.action
    if (action === 'list') return listTargets(inst)
    const targets = await pageTargets(inst)
    if (action === 'attach') {
      let target = null
      if (args.targetId) target = targets.find((t) => t.targetId === args.targetId)
      else if (args.latest) target = targets.find((t) => t.targetId !== inst.targetId)
      else if (args.urlContains) target = targets.find((t) => t.url.includes(args.urlContains))
      if (!target) {
        if (args.targetId) throw new Error('目标不存在或不是本实例的页面：' + args.targetId)
        throw new Error('找不到目标页签')
      }
      await attachTarget(inst, target.targetId)
      return { ok: true, targetId: target.targetId, url: target.url }
    }
    if (action === 'close') {
      const target = args.targetId
        ? targets.find((t) => t.targetId === args.targetId)
        : targets.find((t) => t.targetId === inst.targetId)
      if (!target) throw new Error('找不到要关闭的页签')
      return closePage(inst, target.targetId)
    }
    if (action === 'closeOthers') {
      const keep = args.targetId || inst.targetId
      if (!keep) throw new Error('没有保留页签')
      const ids = targets.filter((t) => t.targetId !== keep).map((t) => t.targetId)
      for (const id of ids) await manager.send('Target.closeTarget', { targetId: id }, null, inst.id)
      return { ok: true, closed: ids, kept: keep }
    }
    throw new Error('action 需要 list、attach、close 或 closeOthers')
  }

  // 点击新开页签后自动切过去；只认点击后新出现的页面。
  async function attachNewPage(inst, beforeIds) {
    const end = Date.now() + 2000
    while (Date.now() < end) {
      const ids = await pageTargetIds(inst)
      const fresh = ids.find((id) => !beforeIds.includes(id))
      if (fresh) {
        await attachTarget(inst, fresh)
        return { targetId: fresh }
      }
      await sleep(150)
    }
    return null
  }

  return { pageTargets, pageTargetIds, listTargets, attachTarget, newPage, closePage, targetTool, attachNewPage }
}
