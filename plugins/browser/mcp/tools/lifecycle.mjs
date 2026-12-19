/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\lifecycle.mjs
 * @Description: 实例启动、关闭与环境信息
 */

// 实例生命周期：启动、关闭与环境信息。

import fs from 'node:fs'
import process from 'node:process'

import {
  CHROMIUM, PLUGIN_VERSION, TESSERACT, resolveInstanceId,
} from '../core/config.mjs'

export function createLifecycleTools(manager, { storage }) {
  async function launch(args = {}) {
    const { inst, port, headless } = await manager.launchInstance(args)
    let loaded = null
    if (args.storage) {
      try { loaded = await storage.loadStorage(inst, args.storage) } catch (e) { loaded = { ok: false, error: e.message } }
    }
    return {
      ok: true,
      instanceId: inst.id,
      port,
      width: inst.viewport.width,
      height: inst.viewport.height,
      headless,
      ...(loaded ? { storage: loaded } : {}),
    }
  }

  async function close(args = {}) {
    const ids = manager.instanceIds()
    if (args.saveStorage) {
      if (args.all) throw new Error('saveStorage 需要指定单个实例')
      const id = resolveInstanceId(ids, args.instanceId)
      const inst = manager.getInstance(id)
      const saved = await storage.saveStorage(inst, args.saveStorage)
      await manager.closeInstance(inst)
      return { ok: true, closed: [id], saved: saved.path }
    }
    if (args.all) {
      for (const id of ids) {
        const inst = manager.getInstance(id)
        if (inst) await manager.closeInstance(inst)
      }
      return { ok: true, closed: ids }
    }
    if (!args.instanceId && ids.length === 0) return { ok: true, closed: [] }
    const id = resolveInstanceId(ids, args.instanceId)
    await manager.closeInstance(manager.getInstance(id))
    return { ok: true, closed: [id] }
  }

  function info() {
    const state = manager.state()
    return {
      ok: true,
      version: PLUGIN_VERSION,
      chromium: CHROMIUM,
      chromiumExists: fs.existsSync(CHROMIUM),
      tesseract: TESSERACT,
      tesseractExists: fs.existsSync(TESSERACT),
      port: state.port,
      headless: state.headless,
      display: process.env.DISPLAY || process.env.WAYLAND_DISPLAY || (fs.existsSync('/tmp/.X11-unix/X0') ? ':0 (auto)' : null),
      profile: state.profile,
      instances: manager.listInstances().map((i) => ({
        id: i.id,
        targetId: i.targetId,
        viewport: i.viewport,
        activeFrame: i.activeFrame ? { kind: i.activeFrame.kind, frameId: i.activeFrame.frameId } : null,
        consoleEntries: i.console.length,
        dialogs: i.dialogs.length,
        downloads: i.downloads.length,
      })),
    }
  }

  return { launch, close, info }
}
