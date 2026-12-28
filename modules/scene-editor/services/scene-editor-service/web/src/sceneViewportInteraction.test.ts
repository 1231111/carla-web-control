/** Real pointer handlers and command history; only the WebGL host/asset bytes are substitutes. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as T from 'three'
import { SceneViewportController, type PoseUpdate } from './sceneViewport'
import { addActor, addNativeActor, bindNativeRoad, composerDraft, createComposerState, moveActors, redo, selectActors, setActorRoute, undo } from './sceneComposer'
import { nativeCatalogFixture } from './nativeAssets.fixture'
import { asset as viewportAsset } from './sceneViewport.fixture'

class Canvas extends EventTarget {
  style: Record<string, string> = {}
  tabIndex = 0
  captures = new Set<number>()
  setAttribute() {}
  focus() {}
  remove() {}
  getBoundingClientRect() { return { left: 0, top: 0, width: 800, height: 600 } }
  setPointerCapture(id: number) { this.captures.add(id) }
  hasPointerCapture(id: number) { return this.captures.has(id) }
  releasePointerCapture(id: number) { this.captures.delete(id) }
}

vi.mock('three', async original => {
  const module = await original<typeof import('three')>()
  return { ...module, WebGLRenderer: class {
    domElement = new Canvas()
    capabilities = { getMaxAnisotropy: () => 16 }
    info = { render: { calls: 0, triangles: 0 } }
    outputColorSpace = ''
    private ratio = 1
    setPixelRatio(value: number) { this.ratio = value }
    getPixelRatio() { return this.ratio }
    setSize() {}
    getDrawingBufferSize(target: T.Vector2) { return target.set(800 * this.ratio, 600 * this.ratio) }
    render() {}
    dispose() {}
    forceContextLoss() {}
  }, TextureLoader: class { load() { return new module.Texture() } } }
})
vi.mock('three/addons/controls/OrbitControls.js', () => ({ OrbitControls: class {
  target = new T.Vector3()
  enabled = true
  maxPolarAngle = 0
  addEventListener() {}
  removeEventListener() {}
  update() {}
  dispose() {}
} }))
vi.mock('./editorTexture', () => ({ loadEditorTexture: () => new T.Texture() }))
vi.mock('./sceneAssetCache', async original => {
  const module = await original<typeof import('./sceneAssetCache')>()
  return { ...module, createSceneAssetCache: () => new module.SceneAssetCache({
    load: async () => new Uint8Array(), parse: async () => {
      const root = new T.Group()
      root.add(new T.Mesh(new T.BoxGeometry(1, 1, 1), new T.MeshStandardMaterial()))
      return module.preparePrototype(root)
    }, dispose: model => model.dispose(),
  }) }
})

const mounted: SceneViewportController[] = []
beforeEach(() => {
  const windowHost = new EventTarget() as EventTarget & { devicePixelRatio: number }
  windowHost.devicePixelRatio = 1
  vi.stubGlobal('window', windowHost)
  vi.stubGlobal('requestAnimationFrame', () => 1)
  vi.stubGlobal('cancelAnimationFrame', () => {})
  vi.stubGlobal('ResizeObserver', class { observe() {}; disconnect() {} })
})
afterEach(() => { mounted.splice(0).forEach(viewport => viewport.dispose()); vi.restoreAllMocks(); vi.unstubAllGlobals() })

function setup(ids = ['A', 'B'], supplied = viewportAsset()) {
  const state = createComposerState(), record = supplied
  const role = ['traffic-light', 'obstacle', 'road-marking'].includes(record.kind) ? 'static' : 'traffic'
  for (const [index, id] of ids.entries()) {
    const actor = addActor(state, record, role, { x: index * 5, y: 2, z: .5 })
    actor.id = id
  }
  state.undo = []; state.redo = []
  selectActors(state, ids)
  const events = { select: vi.fn((selected: string[]) => selectActors(state, selected)),
    poses: vi.fn((poses: PoseUpdate[]) => moveActors(state, poses)),
    route: vi.fn((update: { id: string; route: { x: number; y: number; z: number }[] }) => setActorRoute(state, update.id, update.route)),
    error: vi.fn(), box: vi.fn(), stats: vi.fn() }
  let canvas: Canvas | undefined
  const host = { appendChild: (value: Canvas) => { canvas = value }, getBoundingClientRect: () => ({ width: 800, height: 600 }) }
  const viewport = new SceneViewportController(host as unknown as HTMLElement, events)
  mounted.push(viewport)
  viewport.setActors(state.actors, [record]); viewport.select(state.selectedIds)
  const internal = viewport as any
  vi.spyOn(internal.layer, 'pick').mockReturnValue('A')
  vi.spyOn(internal, 'ground').mockImplementation((...args: unknown[]) => {
    const [point, z] = args as [T.Vector2, number]
    return { x: point.x, y: point.y, z }
  })
  return { viewport, state, events, canvas: canvas!, internal }
}
function pointer(canvas: Canvas, name: string, x: number, y: number, extra = {}) {
  const event = new Event(name)
  Object.assign(event, { button: 0, isPrimary: true, pointerId: 1, clientX: x, clientY: y,
    ctrlKey: false, metaKey: false, shiftKey: false, ...extra })
  canvas.dispatchEvent(event)
}

describe('真实控制器手势与单次持久事务', () => {
  it.each(['move', 'rotate'] as const)('原生位姿标记%s仍经真实手势提交同一文档，一次群组撤销不改精确引用', mode => {
    const { viewport, state, events, canvas } = setup([]), catalog = nativeCatalogFixture()
    bindNativeRoad(state, catalog, .8)
    addNativeActor(state, catalog, catalog.assets[0]!, 'ego', 7).id = 'A'
    addNativeActor(state, catalog, catalog.assets[0]!, 'traffic', 9).id = 'B'
    state.undo = []; state.redo = []; selectActors(state, ['A', 'B'])
    viewport.setActors(state.actors, [], ['A', 'B']); viewport.select(state.selectedIds); viewport.setMode(mode, false)
    const before = composerDraft(state)
    pointer(canvas, 'pointerdown', 10, 10); pointer(canvas, 'pointermove', 30, 35)
    expect(composerDraft(state)).toEqual(before)
    pointer(canvas, 'pointerup', 30, 35)
    expect(events.poses).toHaveBeenCalledOnce(); expect(state.undo).toHaveLength(1)
    expect(state.actors.map(actor => actor.assetDigest)).toEqual(before.actors.map(actor => actor.assetDigest))
    expect(state.provenance).toEqual(before.provenance)
    expect(state.actors[0]!.pose).not.toEqual(before.actors[0]!.pose)
    undo(state); expect(composerDraft(state)).toEqual(before)
  })
  it('组中含借用地图原生灯时不启动移动/旋转预览或提交，原文档保持', () => {
    const { viewport, state, events, canvas } = setup([]), catalog = nativeCatalogFixture()
    bindNativeRoad(state, catalog, .8)
    addNativeActor(state, catalog, catalog.assets[0]!, 'ego', 7).id = 'A'
    addNativeActor(state, catalog, catalog.assets[2]!, 'static', -1).id = 'B'
    state.undo = []; state.redo = []; selectActors(state, ['A', 'B'])
    viewport.setActors(state.actors, [], ['A', 'B']); viewport.select(state.selectedIds)
    const before = composerDraft(state)
    for (const mode of ['move', 'rotate'] as const) {
      viewport.setMode(mode, false)
      pointer(canvas, 'pointerdown', 10, 10); pointer(canvas, 'pointermove', 30, 35); pointer(canvas, 'pointerup', 30, 35)
    }
    expect(events.poses).not.toHaveBeenCalled(); expect(state.undo).toHaveLength(0)
    expect(composerDraft(state)).toEqual(before)
    expect(events.error).toHaveBeenCalledWith(expect.stringContaining('地图原生灯位姿固定'))
  })
  it('dropPoint以真实相机射线返回ENU米，不改变文档，拒绝界外/无效/平行与只读视口', () => {
    const { viewport, state, internal, canvas } = setup([])
    vi.mocked(internal.ground).mockRestore()
    const before = composerDraft(state)
    internal.camera.position.set(0, 10, 10); internal.camera.lookAt(0, 0, 0); internal.camera.updateProjectionMatrix()
    const center = viewport.dropPoint(400, 300)!
    expect(center.x).toBeCloseTo(0); expect(center.y).toBeCloseTo(0); expect(center.z).toBe(0)
    const side = viewport.dropPoint(600, 300)!
    expect(side.x).not.toBeCloseTo(center.x); expect(Math.abs(side.x)).toBeLessThan(100)
    for (const point of [[-1, 200], [801, 200], [400, 601], [NaN, 300], [400, Infinity]]) expect(viewport.dropPoint(point[0], point[1])).toBeNull()
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValueOnce({ left: 0, top: 0, width: 0, height: 600 })
    expect(viewport.dropPoint(0, 0)).toBeNull()
    internal.camera.position.set(0, 10, 10); internal.camera.lookAt(0, 10, 0)
    expect(viewport.dropPoint(400, 300)).toBeNull()
    viewport.setMode('move', true); expect(viewport.dropPoint(400, 300)).toBeNull()
    expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(0)
    viewport.dispose(); expect(viewport.dropPoint(400, 300)).toBeNull()
  })
  it.each(['vehicle', 'pedestrian', 'cyclist', 'traffic-light', 'obstacle', 'road-marking'] as const)('%s使用相同真实移动/航向手势且每步单次事务可撤销重做', kind => {
    const record = { ...viewportAsset(), kind }
    const { viewport, state, events, canvas } = setup(['A'], record)
    for (const mode of ['move', 'rotate'] as const) {
      viewport.setMode(mode, false); const before = composerDraft(state), history = state.undo.length
      pointer(canvas, 'pointerdown', 10, 10); pointer(canvas, 'pointermove', 30, 35)
      expect(composerDraft(state)).toEqual(before)
      pointer(canvas, 'pointerup', 30, 35); expect(state.undo).toHaveLength(history + 1)
      const after = composerDraft(state); expect(after.actors[0]!.pose).not.toEqual(before.actors[0]!.pose)
      undo(state); expect(composerDraft(state)).toEqual(before); redo(state); expect(composerDraft(state)).toEqual(after)
    }
    expect(events.poses).toHaveBeenCalledTimes(2)
  })
  it.each(['move', 'rotate'] as const)('%s预览不修改文档，抬起恰好提交一次完整群组且可撤销重做', mode => {
    const { viewport, state, events, canvas } = setup()
    viewport.setMode(mode, false)
    const before = composerDraft(state)
    pointer(canvas, 'pointerdown', 10, 10)
    pointer(canvas, 'pointermove', 20, 25)
    pointer(canvas, 'pointermove', 30, 35)
    expect(composerDraft(state)).toEqual(before)
    expect(state.undo).toHaveLength(0)
    pointer(canvas, 'pointerup', 30, 35)
    expect(events.poses).toHaveBeenCalledOnce()
    expect(events.poses.mock.calls[0][0].map(row => row.id)).toEqual(['A', 'B'])
    expect(state.undo).toHaveLength(1)
    const after = composerDraft(state)
    expect(after.actors.map(row => mode === 'move' ? row.pose.x : row.pose.yawDeg)).toEqual(mode === 'move' ? [20, 25] : [10, 10])
    undo(state); expect(composerDraft(state)).toEqual(before)
    redo(state); expect(composerDraft(state)).toEqual(after)
  })

  it('Ctrl与Shift多选后拖动任一已选Actor，整组同幅移动并保留相对位置', () => {
    const { viewport, state, events, canvas, internal } = setup()
    selectActors(state, []); viewport.select([])
    viewport.setMode('move', false)
    pointer(canvas, 'pointerdown', 10, 10, { ctrlKey: true }); pointer(canvas, 'pointerup', 10, 10)
    expect(state.selectedIds).toEqual(['A'])
    internal.layer.pick.mockReturnValue('B')
    pointer(canvas, 'pointerdown', 20, 10, { shiftKey: true }); pointer(canvas, 'pointerup', 20, 10)
    expect(state.selectedIds).toEqual(['A', 'B'])
    internal.layer.pick.mockReturnValue('A')

    const before = composerDraft(state)
    pointer(canvas, 'pointerdown', 10, 10); pointer(canvas, 'pointermove', 35, 24); pointer(canvas, 'pointerup', 35, 24)
    const after = composerDraft(state)
    expect(events.poses).toHaveBeenCalledOnce()
    expect(after.actors.map(row => row.id)).toEqual(['A', 'B'])
    expect(after.actors[0]!.pose.x - before.actors[0]!.pose.x).toBeCloseTo(25)
    expect(after.actors[1]!.pose.x - before.actors[1]!.pose.x).toBeCloseTo(25)
    expect(after.actors[0]!.pose.y - before.actors[0]!.pose.y).toBeCloseTo(14)
    expect(after.actors[1]!.pose.y - before.actors[1]!.pose.y).toBeCloseTo(14)
    expect(after.actors[1]!.pose.x - after.actors[0]!.pose.x).toBeCloseTo(before.actors[1]!.pose.x - before.actors[0]!.pose.x)
    expect(state.undo).toHaveLength(1)
    undo(state); expect(composerDraft(state)).toEqual(before)
    redo(state); expect(composerDraft(state)).toEqual(after)
  })

  it.each(['pointercancel', 'lostpointercapture', 'Escape', 'blur'])('%s取消只恢复预览，无命令或历史', cancel => {
    const { viewport, state, events, canvas } = setup()
    viewport.setMode('move', false)
    const before = composerDraft(state)
    pointer(canvas, 'pointerdown', 10, 10); pointer(canvas, 'pointermove', 30, 35)
    if (cancel === 'Escape') { const event = new Event('keydown'); Object.assign(event, { key: 'Escape' }); window.dispatchEvent(event) }
    else if (cancel === 'blur') window.dispatchEvent(new Event('blur'))
    else pointer(canvas, cancel, 30, 35)
    pointer(canvas, 'pointerup', 30, 35)
    expect(events.poses).not.toHaveBeenCalled(); expect(events.route).not.toHaveBeenCalled()
    expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(0)
  })

  it.each(['move', 'rotate'] as const)('所选目标含缺失业务对象时%s整手势拒绝，不能悄悄只改可见对象', mode => {
    const { viewport, state, events, canvas } = setup()
    // This is the controller input produced by the old renderActors filter:
    // list selection still names B while the viewport only receives A.
    viewport.setActors(state.actors.filter(row => row.id === 'A'), [viewportAsset()])
    viewport.setMode(mode, false)
    const before = composerDraft(state)
    pointer(canvas, 'pointerdown', 10, 10); pointer(canvas, 'pointermove', 30, 35); pointer(canvas, 'pointerup', 30, 35)
    expect(events.poses).not.toHaveBeenCalled()
    expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(0)
    expect(events.error).toHaveBeenCalledWith(expect.stringMatching(/所选|解析|目标/))
  })

  it('完整业务对象即使资产缺失也保留群组位姿，渲染层仍拒绝缺模型', async () => {
    const { viewport, state, events, canvas } = setup()
    state.actors[1].assetId = 'missing-asset'
    viewport.setActors(state.actors, [viewportAsset()])
    viewport.setMode('move', false)
    await vi.waitFor(() => expect(viewport.diagnostics().instanceCount).toBe(1))
    pointer(canvas, 'pointerdown', 10, 10); pointer(canvas, 'pointermove', 30, 35); pointer(canvas, 'pointerup', 30, 35)
    expect(events.poses.mock.calls[0][0].map(row => row.id)).toEqual(['A', 'B'])
    expect(state.actors.map(row => row.pose.x)).toEqual([20, 25])
    expect(events.error).toHaveBeenCalledWith(expect.stringContaining('缺少唯一匹配'))
  })

  it('原选择含非有限业务位姿时整手势拒绝，不能写坏可见对象', () => {
    const { viewport, state, events, canvas } = setup()
    state.actors[1].pose.x = Number.NaN
    viewport.setActors(state.actors, [viewportAsset()]); viewport.setMode('move', false)
    const before = composerDraft(state)
    pointer(canvas, 'pointerdown', 10, 10); pointer(canvas, 'pointermove', 30, 35); pointer(canvas, 'pointerup', 30, 35)
    expect(events.poses).not.toHaveBeenCalled(); expect(composerDraft(state)).toEqual(before)
    expect(events.error).toHaveBeenCalledWith(expect.stringContaining('整次手势未应用'))
  })

  it('手势进行中进入只读锁会取消预览，后到pointerup不能提交', () => {
    const { viewport, state, events, canvas } = setup()
    const before = composerDraft(state)
    pointer(canvas, 'pointerdown', 10, 10); pointer(canvas, 'pointermove', 30, 35)
    state.session.status = 'unknown'; viewport.setMode('move', true)
    pointer(canvas, 'pointerup', 30, 35)
    expect(events.poses).not.toHaveBeenCalled(); expect(composerDraft(state)).toEqual(before)
    expect(state.undo).toHaveLength(0); expect(state.session.status).toBe('unknown')
  })

  it('路线的真实点击/拖点/Shift删除均一次提交，取消不增加历史', () => {
    const { viewport, state, events, canvas, internal } = setup(['A'])
    state.actors[0].role = 'traffic'; state.actors[0].kind = 'pedestrian'
    viewport.setActors(state.actors, []); viewport.setMode('route', false)
    const hit = vi.spyOn(internal, 'routeHit').mockReturnValue(-1)
    const resync = () => { viewport.setActors(state.actors, []); viewport.select(state.selectedIds) }
    pointer(canvas, 'pointerdown', 10, 20); pointer(canvas, 'pointerup', 10, 20); resync()
    pointer(canvas, 'pointerdown', 30, 40); pointer(canvas, 'pointerup', 30, 40); resync()
    expect(state.actors[0].route).toEqual([{ x: 10, y: 20, z: .5 }, { x: 30, y: 40, z: .5 }])
    const beforeMove = composerDraft(state)
    hit.mockReturnValue(0)
    pointer(canvas, 'pointerdown', 10, 20); pointer(canvas, 'pointermove', 15, 25)
    expect(composerDraft(state)).toEqual(beforeMove)
    pointer(canvas, 'pointerup', 15, 25); resync()
    const moved = composerDraft(state), historyCount = state.undo.length
    expect(moved.actors[0].route[0]).toEqual({ x: 15, y: 25, z: .5 })
    pointer(canvas, 'pointerdown', 15, 25); pointer(canvas, 'pointermove', 99, 99); pointer(canvas, 'pointercancel', 99, 99)
    expect(composerDraft(state)).toEqual(moved); expect(state.undo).toHaveLength(historyCount)
    pointer(canvas, 'pointerdown', 15, 25, { shiftKey: true }); pointer(canvas, 'pointerup', 15, 25, { shiftKey: true })
    expect(state.actors[0].route).toEqual([{ x: 30, y: 40, z: .5 }])
    expect(events.route).toHaveBeenCalledTimes(4); expect(state.undo).toHaveLength(4)
    undo(state); expect(composerDraft(state)).toEqual(moved)
    redo(state); expect(state.actors[0].route).toHaveLength(1)
  })

  it.each([false, true])('框选追加=%s只改变选择且不创建持久历史', additive => {
    const { viewport, state, events, canvas, internal } = setup()
    viewport.select(['A']); selectActors(state, ['A'])
    viewport.setMode('box', false)
    vi.spyOn(internal.layer, 'inBox').mockReturnValue(['B'])
    const before = composerDraft(state)
    pointer(canvas, 'pointerdown', 10, 10, { shiftKey: additive })
    pointer(canvas, 'pointermove', 30, 35, { shiftKey: additive })
    pointer(canvas, 'pointerup', 30, 35, { shiftKey: additive })
    expect(state.selectedIds).toEqual(additive ? ['A', 'B'] : ['B'])
    expect(events.box.mock.calls.at(-1)).toEqual([])
    expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(0)
  })
})
