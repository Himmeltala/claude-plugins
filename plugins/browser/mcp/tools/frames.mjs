/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\tools\frames.mjs
 * @Description: iframe 列表、进入与退出
 */

// iframe 列表、进入与退出。

export function createFrameTools(manager) {
  async function list(inst) {
    return manager.listFrames(inst)
  }

  async function attach(inst, frameId) {
    return manager.attachFrame(inst, frameId)
  }

  async function main(inst) {
    await manager.leaveFrame(inst)
    return { ok: true, frameId: inst.mainFrameId, kind: 'main' }
  }

  return { list, attach, main }
}
