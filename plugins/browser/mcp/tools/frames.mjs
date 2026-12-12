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
