import { describe, expect, it, vi } from 'vitest'
import { createSceneLeaveGuard, type SceneLeavePrompt, type SceneLeaveState } from './sceneLeaveGuard'
function fixture() {
  const state: SceneLeaveState = { dirty: true, busy: false, unknown: false, canSave: true }, save = vi.fn<() => Promise<boolean>>()
  let prompt: SceneLeavePrompt | null = null
  const guard = createSceneLeaveGuard(() => state, save, value => { prompt = value })
  return { state, save, guard, prompt: () => prompt }
}
describe('场景离开事务', () => {
  it('干净无在途文档直接离开；有修改则等待确认', async () => {
    const f = fixture(); f.state.dirty = false; expect(await f.guard.request('/roads')).toBe(true); expect(f.prompt()).toBeNull()
    f.state.dirty = true; const pending = f.guard.request('/roads'); expect(f.prompt()?.target).toBe('/roads'); await f.guard.choose('cancel'); expect(await pending).toBe(false); expect(f.state.dirty).toBe(true)
  })
  it('明确放弃只放行导航，不执行写入或改文档', async () => {
    const f = fixture(), pending = f.guard.request('/assets'); await f.guard.choose('discard'); expect(await pending).toBe(true); expect(f.save).not.toHaveBeenCalled(); expect(f.state.dirty).toBe(true)
  })
  it('保存必须确认且没有新修改后才放行', async () => {
    const f = fixture(), pending = f.guard.request('/roads'); f.save.mockImplementation(async () => { f.state.dirty = false; return true }); await f.guard.choose('save'); expect(await pending).toBe(true); expect(f.save).toHaveBeenCalledOnce()
  })
  it.each(['false', 'throw', 'new-change', 'unknown'])('保存%s时保留导航和草稿', async mode => {
    const f = fixture(), pending = f.guard.request('/roads')
    f.save.mockImplementation(async () => { if (mode === 'throw') throw new Error('写入被拒绝'); if (mode === 'unknown') f.state.unknown = true; return mode !== 'false' })
    await f.guard.choose('save'); expect(f.prompt()?.error).toBeTruthy(); expect(f.state.dirty).toBe(true); await f.guard.choose('cancel'); expect(await pending).toBe(false)
  })
  it.each(['busy', 'unknown'] as const)('%s时不能放弃或重复写，干净文档也要保护在途操作', async flag => {
    const f = fixture(); f.state[flag] = true; f.state.dirty = false; const pending = f.guard.request('/roads'); await f.guard.choose('discard'); await f.guard.choose('save'); expect(f.prompt()?.error).toBeTruthy(); expect(f.save).not.toHaveBeenCalled(); await f.guard.choose('cancel'); expect(await pending).toBe(false)
  })
  it('不可保存档案禁止保存离开；明确放弃仍由用户选择', async () => {
    const f = fixture(); f.state.canSave = false; const pending = f.guard.request('/roads'); await f.guard.choose('save'); expect(f.save).not.toHaveBeenCalled(); expect(f.prompt()?.error).toContain('解析'); await f.guard.choose('discard'); expect(await pending).toBe(true)
  })
  it('重复导航和点击不重发保存，销毁后迟到结果不导航', async () => {
    const f = fixture(); let resolve!: (value: boolean) => void; f.save.mockReturnValue(new Promise(r => { resolve = r })); const pending = f.guard.request('/roads')
    expect(await f.guard.request('/assets')).toBe(false); const saving = f.guard.choose('save'); await f.guard.choose('save'); await f.guard.choose('cancel'); expect(f.save).toHaveBeenCalledOnce(); f.guard.dispose(); expect(await pending).toBe(false); f.state.dirty = false; resolve(true); await saving; expect(f.prompt()).toBeNull(); expect(await f.guard.request('/roads')).toBe(false)
  })
})
