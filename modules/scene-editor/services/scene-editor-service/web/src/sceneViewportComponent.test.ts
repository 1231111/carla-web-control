/** Exercise the real Vue wrapper's error propagation without a WebGL context. */
import { createRenderer, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SceneViewport from './SceneViewport.vue'

const controller = vi.hoisted(() => ({ error: undefined as undefined | ((message: string) => void) }))
vi.mock('./sceneViewport', () => ({ SceneViewportController: class {
  constructor(_host: unknown, events: { error(message: string): void }) { controller.error = events.error }
  setMode() {}
  setRoad() {}
  setScript() {}
  setActors() {}
  select() {}
  dispose() {}
} }))
interface Node { text: string; children: Node[]; parent?: Node; props: Record<string, unknown> }
const node = (): Node => ({ text: '', children: [], props: {} })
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
})
