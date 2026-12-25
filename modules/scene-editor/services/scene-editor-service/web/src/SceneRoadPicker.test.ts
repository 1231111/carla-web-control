import { createRenderer, h, nextTick, reactive } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SceneRoadPicker from './SceneRoadPicker.vue'
import { ROAD_DRAG_MIME } from './roadDragTransfer'
import type { BoundSceneRoad } from './sceneRoadBinding'

const calls = vi.hoisted(() => ({ list: vi.fn(), load: vi.fn(), push: vi.fn() }))
vi.mock('./sceneRoadBinding', () => ({ listSavedRoads: calls.list, loadSavedRoad: calls.load }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: calls.push }) }))

type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; focus: ReturnType<typeof vi.fn>; addEventListener(): void; removeEventListener(): void }
function node(type: string): Node { return { type, text: '', props: {}, children: [], focus: vi.fn(), addEventListener() {}, removeEventListener() {} } }
const renderer = createRenderer<Node, Node>({
  createElement: type => node(type), createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
  parentNode: n => n.parent ?? null, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, p, before) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = p; const at = before ? p.children.indexOf(before) : -1; p.children.splice(at < 0 ? p.children.length : at, 0, n) },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) },
  patchProp(n, key, _old, value) { n.props[key] = value },
})
const mounted: ReturnType<typeof renderer.createApp>[] = []
function mount(props: { inline?: boolean; disabled?: boolean; onBind?: (binding: BoundSceneRoad) => void; onClose?: () => void } = {}) {
  const state = reactive(props), root = node('root'), app = renderer.createApp({ render: () => h(SceneRoadPicker, state) })
  app.mount(root); mounted.push(app); return { root, state }
}
function all(root: Node, type?: string): Node[] { return [root, ...root.children.flatMap(child => all(child))].filter(row => !type || row.type === type) }
function text(root: Node): string { return root.text + root.children.map(text).join('') }
function button(root: Node, label: string) { const result = all(root, 'button').find(row => text(row).trim() === label); expect(result, label).toBeTruthy(); return result! }
function road(root: Node) { const result = all(root, 'button').find(row => String(row.props.class).includes('road-row')); expect(result).toBeTruthy(); return result! }
async function settle() { await Promise.resolve(); await Promise.resolve(); await nextTick(); await Promise.resolve(); await nextTick() }
const sha = 'a'.repeat(64)
const binding = { road: { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', fileSha256: sha, sourceFileId: sha, roadMu: .6, segments: [] }, preview: { roads: [{}], signals: [] } } as unknown as BoundSceneRoad

beforeEach(() => {
  calls.list.mockReset().mockResolvedValue([{ sha256: sha, name: '已保存测试道路', bytes: 1024 }])
  calls.load.mockReset().mockResolvedValue(binding); calls.push.mockReset()
})
afterEach(() => { mounted.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('saved road picker in scene object sidebar', () => {
  it('keeps the default modal selection, confirmation and Escape close behavior', async () => {
    const onBind = vi.fn(), onClose = vi.fn(), { root } = mount({ onBind, onClose }); await settle()
    const dialog = all(root, 'section').find(row => row.props.role === 'dialog')!
    expect(dialog.props['aria-modal']).toBe(true); expect(dialog.focus).toHaveBeenCalledOnce()
    expect(all(root, 'header')).toHaveLength(1); expect(all(root, 'footer')).toHaveLength(1)
    expect(road(root).props.draggable).toBe(false)
    road(root).props.onClick(); await settle()
    expect(calls.load).toHaveBeenCalledWith(sha, expect.any(AbortSignal)); expect(onBind).not.toHaveBeenCalled()
    button(root, '绑定此道路').props.onClick(); expect(onBind).toHaveBeenCalledWith(binding)
    const preventDefault = vi.fn(); dialog.props.onKeydown({ key: 'Escape', preventDefault })
    expect(preventDefault).toHaveBeenCalledOnce(); expect(onClose).toHaveBeenCalledOnce()
  })

  it('renders a compact non-modal saved list and drags only a digest reference', async () => {
    const onBind = vi.fn(), { root } = mount({ inline: true, onBind }); await settle()
    expect(all(root).some(row => row.props.role === 'dialog' || row.props['aria-modal'])).toBe(false)
    expect(all(root, 'header')).toHaveLength(0); expect(all(root, 'footer')).toHaveLength(0)
    expect(all(root, 'section').every(row => !row.focus.mock.calls.length)).toBe(true)
    expect(all(root, 'input').some(row => row.props['aria-label'] === '检索已保存道路')).toBe(true)
    expect(text(root)).toContain('拖入道路原件')
    expect(road(root).props.draggable).toBe(true)
    expect(text(road(root))).toContain(sha.slice(0, 12))
    expect(text(road(root))).not.toContain(sha)
    expect(road(root).props.title).toContain(`SHA-256 ${sha}`)
    const dataTransfer = { setData: vi.fn(), effectAllowed: 'none' }, preventDefault = vi.fn()
    road(root).props.onDragstart({ dataTransfer, preventDefault })
    expect(preventDefault).not.toHaveBeenCalled()
    expect(dataTransfer.setData).toHaveBeenCalledExactlyOnceWith(ROAD_DRAG_MIME, JSON.stringify({ schemaVersion: 'aw-hil.road-drag/1', sha256: sha }))
    expect(dataTransfer.effectAllowed).toBe('copy'); expect(calls.load).not.toHaveBeenCalled()
    road(root).props.onClick(); await settle()
    expect(onBind).toHaveBeenCalledExactlyOnceWith(binding)
    button(root, '刷新列表').props.onClick(); await settle(); expect(calls.list).toHaveBeenCalledTimes(2)
  })

  it('blocks dragging and click binding while disabled', async () => {
    const onBind = vi.fn(), { root } = mount({ inline: true, disabled: true, onBind }); await settle()
    expect(road(root).props.disabled).toBe(true); expect(road(root).props.draggable).toBe(false)
    const dataTransfer = { setData: vi.fn() }, preventDefault = vi.fn()
    road(root).props.onDragstart({ dataTransfer, preventDefault }); road(root).props.onClick(); await settle()
    expect(preventDefault).toHaveBeenCalledOnce(); expect(dataTransfer.setData).not.toHaveBeenCalled()
    expect(calls.load).not.toHaveBeenCalled(); expect(onBind).not.toHaveBeenCalled()
  })

  it('cancels stale reads if editing becomes disabled before the original returns', async () => {
    let finish!: (value: BoundSceneRoad) => void
    calls.load.mockImplementation(() => new Promise(resolve => { finish = resolve }))
    const onBind = vi.fn(), { root, state } = mount({ inline: true, disabled: false, onBind }); await settle()
    road(root).props.onClick(); await settle()
    const signal = calls.load.mock.calls[0][1] as AbortSignal
    expect(road(root).props.draggable).toBe(false)
    state.disabled = true; await settle(); expect(signal.aborted).toBe(true)
    finish(binding); await settle(); expect(onBind).not.toHaveBeenCalled()
  })

  it('reports failed authority reads and never binds or traps inline keyboard focus', async () => {
    calls.load.mockRejectedValue(new Error('原件摘要复核失败'))
    const onBind = vi.fn(), onClose = vi.fn(), { root } = mount({ inline: true, onBind, onClose }); await settle()
    road(root).props.onClick(); await settle()
    expect(text(root)).toContain('原件摘要复核失败'); expect(onBind).not.toHaveBeenCalled()
    const preventDefault = vi.fn()
    all(root, 'section')[0].props.onKeydown({ key: 'Escape', preventDefault })
    expect(preventDefault).not.toHaveBeenCalled(); expect(onClose).not.toHaveBeenCalled()
  })
})
