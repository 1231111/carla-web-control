/** A pending navigation never owns or copies scene data. Only confirmed readback permits save-and-leave. */
export interface SceneLeaveState { dirty: boolean; busy: boolean; unknown: boolean; canSave: boolean }
export interface SceneLeavePrompt { target: string; saving: boolean; error: string }
export function createSceneLeaveGuard(read: () => SceneLeaveState, save: () => Promise<boolean>,
  changed: (prompt: SceneLeavePrompt | null) => void) {
  let pending: { target: string; resolve: (allowed: boolean) => void; generation: number } | undefined
  let generation = 0, saving = false, error = '', disposed = false
  function notify() { changed(pending ? { target: pending.target, saving, error } : null) }
  function finish(allowed: boolean) { const current = pending; pending = undefined; saving = false; error = ''; generation++; notify(); current?.resolve(allowed) }
  return {
    request(target: string): Promise<boolean> {
      if (disposed) return Promise.resolve(false)
      const state = read()
      if (!state.dirty && !state.busy && !state.unknown) return Promise.resolve(true)
      if (pending) return Promise.resolve(false) // A later click cannot replace an unresolved navigation.
      return new Promise(resolve => { pending = { target, resolve, generation: ++generation }; error = ''; notify() })
    },
    async choose(action: 'cancel' | 'discard' | 'save') {
      if (!pending || disposed || saving) return
      if (action === 'cancel') { finish(false); return }
      const state = read()
      if (state.busy || state.unknown) { error = state.unknown ? '上次写入结果未知，请先核对主平台；不能把离开视为写入失败或重复提交。' : '当前操作尚未确认，请等待结束后再离开。'; notify(); return }
      if (action === 'discard') { finish(true); return }
      if (!state.canSave) { error = '当前档案不能直接保存，请取消离开并完成解析或另存。'; notify(); return }
      const token = pending.generation; saving = true; error = ''; notify()
      try {
        const confirmed = await save(), current = read()
        if (disposed || !pending || token !== pending.generation) return
        if (confirmed && !current.dirty && !current.busy && !current.unknown) { finish(true); return }
        error = current.unknown ? '保存结果未知，当前编辑保留。请先核对主平台，禁止自动重发。' : '保存未确认或仍有新修改，当前编辑保留，尚未离开。'
      } catch (cause) { if (pending && pending.generation === token) error = cause instanceof Error ? cause.message : '保存失败，当前编辑保留。' }
      finally { if (!disposed && pending?.generation === token) { saving = false; notify() } }
    },
    dispose() { disposed = true; finish(false) },
  }
}
