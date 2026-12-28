/** Exercise the real Vue wrapper's error propagation without a WebGL context. */
import { createRenderer, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SceneViewport from './SceneViewport.vue'
import { nativeCatalogFixture } from './nativeAssets.fixture'

const controller = vi.hoisted(() => ({ error: undefined as undefined | ((message: string) => void), dropPoint: vi.fn() }))
vi.mock('./sceneViewport', () => ({ SceneViewportController: class {
  constructor(_host: unknown, events: { error(message: string): void }) { controller.error = events.error }
  setMode() {}
  setRoad() {}
  setScript() {}
  setActors() {}
  select() {}
  dropPoint(x: number, y: number) { return controller.dropPoint(x, y) }
  dispose() {}
} }))
interface Node { text: string; children: Node[]; parent?: Node; props: Record<string, unknown> }
const node = (): Node => ({ text: '', children: [], props: {} })
const text = (target: Node): string => target.text + target.children.map(text).join('')
const renderer = createRenderer<Node, Node>({
  createElement: () => node(), createText: text => ({ ...node(), text }), createComment: () => node(),
  setText: (target, text) => { target.text = text }, setElementText: (target, text) => { target.text = text; target.children = [] },
  parentNode: target => target.parent ?? null, nextSibling: () => null,
  insert(target, parent) { target.parent = parent; parent.children.push(target) },
  remove(target) { if (target.parent) target.parent.children = target.parent.children.filter(item => item !== target) },
  patchProp: (target, key, _before, value) => { target.props[key] = value },
})
afterEach(() => { controller.error = undefined })

describe('视口错误来源状态传播', () => {
  it('原生地图灯显示固定位置限制并禁移动和航向，标记明确不是GLB模型', () => {
    const root = node(), catalog = nativeCatalogFixture(), binding = catalog.assets[2]!.nativeBinding
    const actor = { id: 'fixed-light', assetId: catalog.assets[2]!.assetId, assetVersion: 1, assetDigest: catalog.assets[2]!.assetDigest, blueprintId: catalog.assets[2]!.blueprintId, kind: 'traffic-light' as const, role: 'static' as const, nativeBinding: binding, pose: catalog.source.mapActors[0]!.poseENU, route: [] }
    const app = renderer.createApp(SceneViewport, { actors: [actor], assets: [], road: null, selectedIds: [actor.id], nativeActorIds: [actor.id] })
    app.mount(root)
    try {
      expect(text(root)).toContain('原生位姿标记，无 GLB 模型预览')
      expect(text(root)).toContain('地图原生灯位姿固定')
      const nodes = (value: Node): Node[] => [value, ...value.children.flatMap(nodes)]
      for (const id of ['viewport-move', 'viewport-rotate']) expect(nodes(root).find(row => row.props['data-testid'] === id)?.props.disabled).toBe(true)
    } finally { app.unmount() }
  })
  it('暴露控制器的真实落点结果，只读或控制器不可用时不猜测坐标', async () => {
    controller.dropPoint.mockReturnValue({ x: 7, y: -4, z: 0 })
    const root = node(), app = renderer.createApp(SceneViewport, { actors: [], assets: [], road: null, selectedIds: [] })
    const instance = app.mount(root) as unknown as { dropPoint(x: number, y: number): { x: number; y: number; z: number } | null }
    try {
      expect(instance.dropPoint(123, 456)).toEqual({ x: 7, y: -4, z: 0 })
      expect(controller.dropPoint).toHaveBeenCalledWith(123, 456)
      controller.dropPoint.mockReturnValue(null); expect(instance.dropPoint(123, 456)).toBeNull()
    } finally { app.unmount() }
    const readonly = renderer.createApp(SceneViewport, { actors: [], assets: [], road: null, selectedIds: [], readonly: true })
    const read = readonly.mount(node()) as unknown as { dropPoint(x: number, y: number): null }
    controller.dropPoint.mockClear()
    try { expect(read.dropPoint(123,456)).toBeNull(); expect(controller.dropPoint).not.toHaveBeenCalled() } finally { readonly.unmount() }
  })
  it('缺失资产错误恢复为空时也通知父页，后续真实错误仍继续发布', async () => {
    const reported = vi.fn(), root = node()
    const app = renderer.createApp(SceneViewport, { actors: [], assets: [], road: null, selectedIds: [], onError: reported })
    app.mount(root)
    try {
      controller.error!('测试资产缺失'); await nextTick()
      controller.error!(''); await nextTick()
      controller.error!('另一真实模型校验失败'); await nextTick()
      expect(reported.mock.calls).toEqual([['测试资产缺失'], [''], ['另一真实模型校验失败']])
    } finally { app.unmount() }
  })

  it('明确提示多选后拖动任一对象可整体移动', () => {
    const root = node(), app = renderer.createApp(SceneViewport, {
      actors: [], assets: [], road: null, selectedIds: ['A', 'B'],
    })
    app.mount(root)
    try { expect(text(root)).toContain('已选 2 个 · 拖动任一对象可整体移动') }
    finally { app.unmount() }
  })
})
