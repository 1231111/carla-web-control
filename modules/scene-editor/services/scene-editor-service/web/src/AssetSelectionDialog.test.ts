import { createRenderer, h, nextTick, reactive } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AssetSelectionDialog from './AssetSelectionDialog.vue'
import { ACTOR_DRAG_MIME } from './actorDragTransfer'
import type { ActorAssetRecord, ActorKind } from './assetTypes'

const calls = vi.hoisted(() => ({ load: vi.fn() }))
vi.mock('./assetTypes', async importOriginal => ({ ...await importOriginal<typeof import('./assetTypes')>(), getAssetVersion: calls.load }))
type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; tagName: string; options: Node[]; value?: unknown; selected?: boolean; multiple?: boolean; focus(): void; addEventListener(): void; removeEventListener(): void }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(row => row.type === 'option') }, focus() {}, addEventListener() {}, removeEventListener() {} })
const renderer = createRenderer<Node, Node>({
  createElement: type => node(type), createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] }, parentNode: n => n.parent ?? null, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, p, before) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = p; const at = before ? p.children.indexOf(before) : -1; p.children.splice(at < 0 ? p.children.length : at, 0, n) },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) }, patchProp: (n, key, _old, value) => { n.props[key] = value; if (key === 'value') n.value = value },
})
const mounted: ReturnType<typeof renderer.createApp>[] = []
function mount(props: Record<string, any> = {}) { const root = node('root'), state = reactive(props), app = renderer.createApp({ render: () => h(AssetSelectionDialog as any, state as any) }); app.mount(root); mounted.push(app); return { root, state } }
function all(root: Node, type?: string): Node[] { return [root, ...root.children.flatMap(child => all(child))].filter(row => !type || row.type === type) }
const text = (root: Node): string => root.text + root.children.map(text).join('')
function button(root: Node, label: string) { const result = all(root, 'button').find(row => text(row).trim() === label); expect(result, label).toBeTruthy(); return result! }
function rows(root: Node) { return all(root, 'button').filter(row => String(row.props.class).includes('asset-row')) }
async function settle() { await Promise.resolve(); await Promise.resolve(); await nextTick(); await Promise.resolve(); await nextTick() }
function asset(kind: ActorKind = 'vehicle', patch: Partial<ActorAssetRecord> = {}): ActorAssetRecord {
  return { assetId: 'asset-' + kind, version: 2, versionNumbers: [2, 1], kind, name: '精确' + kind, source: { sha256: 'a'.repeat(64) }, license: { name: '测试来源' }, collision: { shape: kind === 'road-marking' ? 'none' : 'box' }, available: true, frameDeclaration: {}, placementReady: true, ...patch } as ActorAssetRecord
}
function data() { return { setData: vi.fn(), effectAllowed: 'none' } }
beforeEach(() => { calls.load.mockReset(); vi.stubGlobal('document', { activeElement: null }) })
afterEach(() => { mounted.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('inline exact participant asset library', () => {
  it('preserves modal explicit role, exact-version loading and final confirmation', async () => {
    const record = asset(), onChoose = vi.fn(), onClose = vi.fn(), { root } = mount({ assets: [record], role: 'ego', onChoose, onClose })
    expect(all(root).some(row => row.props.role === 'dialog' && row.props['aria-modal'] === true)).toBe(true)
    expect(rows(root)[0].props.draggable).toBe(false)
    calls.load.mockResolvedValue(record); rows(root)[0].props.onClick(); await settle()
    expect(calls.load).toHaveBeenCalledWith(record.assetId, 2, expect.any(AbortSignal)); expect(onChoose).not.toHaveBeenCalled()
    button(root, '使用所选版本').props.onClick(); expect(onChoose).toHaveBeenCalledWith({ asset: record, role: 'ego' })
    all(root, 'div')[0].props.onKeydown({ key: 'Escape' }); expect(onClose).toHaveBeenCalledOnce()
  })

  it('does not default a vehicle to ego and sends only an exact reference after an explicit role choice', async () => {
    const record = asset(), { root } = mount({ assets: [record], inline: true })
    expect(all(root).some(row => row.props.role === 'dialog' || row.props['aria-modal'])).toBe(false)
    expect(rows(root)[0].props.draggable).toBe(false); expect(text(rows(root)[0])).toContain('先选车辆角色')
    expect(rows(root)[0].props.title).toContain('请先明确选择车辆角色')
    const roleSelect = all(root, 'select').find(row => row.props['aria-label'] === '制作对象角色')!; roleSelect.props['onUpdate:modelValue']('traffic'); await settle()
    expect(rows(root)[0].props.draggable).toBe(true)
    expect(text(rows(root)[0])).toContain(record.source.sha256.slice(0, 12))
    expect(text(rows(root)[0])).not.toContain(record.source.sha256)
    expect(rows(root)[0].props.title).toContain(`SHA-256 ${record.source.sha256}`)
    const transfer = data(), preventDefault = vi.fn(); rows(root)[0].props.onDragstart({ dataTransfer: transfer, preventDefault })
    expect(preventDefault).not.toHaveBeenCalled(); expect(transfer.effectAllowed).toBe('copy')
    expect(transfer.setData).toHaveBeenCalledExactlyOnceWith(ACTOR_DRAG_MIME, JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', assetId: record.assetId, version: 2, role: 'traffic', sourceSha256: record.source.sha256 }))
    expect(calls.load).not.toHaveBeenCalled()
  })

  it.each(['pedestrian', 'cyclist', 'traffic-light', 'obstacle', 'road-marking'] as ActorKind[])('uses the permitted role for %s and verifies click selection again', async kind => {
    const record = asset(kind), onChoose = vi.fn(), { root } = mount({ assets: [record], inline: true, onChoose })
    const role = kind === 'pedestrian' || kind === 'cyclist' ? 'traffic' : 'static'
    expect(rows(root)[0].props.draggable).toBe(true)
    if (kind === 'road-marking') expect(text(rows(root)[0])).toContain('原生未接入')
    const transfer = data(); rows(root)[0].props.onDragstart({ dataTransfer: transfer, preventDefault: vi.fn() })
    expect(JSON.parse(transfer.setData.mock.calls[0][1]).role).toBe(role)
    calls.load.mockResolvedValue(record); rows(root)[0].props.onClick(); await settle()
    expect(onChoose).toHaveBeenCalledExactlyOnceWith({ asset: record, role })
    expect(calls.load).toHaveBeenCalledWith(record.assetId, record.version, expect.any(AbortSignal))
  })

  it('shows missing original, frame, placement and bundle reasons and blocks dragging them', async () => {
    const records = [asset('obstacle', { assetId: 'no-original', available: false, availabilityError: '原件缺失' }), asset('obstacle', { assetId: 'no-frame', frameDeclaration: undefined }), asset('obstacle', { assetId: 'bad-placement', placementReady: false, frameError: '坐标核验未通过' }), asset('obstacle', { assetId: 'no-bundle', productionBundle: { available: false, availabilityError: '制作包缺件' } as any })]
    const { root } = mount({ assets: records, inline: true })
    const rowTitles = rows(root).map(row => String(row.props.title))
    for (const reason of ['原件缺失', '坐标待审核', '坐标核验未通过', '制作包缺件']) {
      expect(rowTitles.some(title => title.endsWith(reason))).toBe(true)
    }
    for (const row of rows(root)) { expect(row.props.draggable).toBe(false); const transfer = data(), preventDefault = vi.fn(); row.props.onDragstart({ dataTransfer: transfer, preventDefault }); expect(preventDefault).toHaveBeenCalledOnce(); expect(transfer.setData).not.toHaveBeenCalled() }
  })

  it('keeps the read-back historical version and its digest in subsequent drag data', async () => {
    const record = asset('obstacle'), older = { ...record, version: 1, source: { ...record.source, sha256: 'b'.repeat(64) } }, onChoose = vi.fn()
    const { root } = mount({ assets: [record], inline: true, onChoose })
    calls.load.mockResolvedValueOnce(record); rows(root)[0].props.onClick(); await settle()
    const versions = all(root, 'select').find(row => row.props['aria-label'] === '制作资产精确版本')!
    versions.props['onUpdate:modelValue'](1); calls.load.mockResolvedValueOnce(older); versions.props.onChange(); await settle()
    const transfer = data(); rows(root)[0].props.onDragstart({ dataTransfer: transfer, preventDefault: vi.fn() })
    expect(JSON.parse(transfer.setData.mock.calls[0][1])).toMatchObject({ assetId: record.assetId, version: 1, sourceSha256: 'b'.repeat(64), role: 'static' })
    expect(onChoose).toHaveBeenLastCalledWith({ asset: older, role: 'static' })
  })

  it('does not reuse a formerly available selected record after a catalog refresh', async () => {
    const record = asset('obstacle'), { root, state } = mount({ assets: [record], inline: true })
    calls.load.mockResolvedValueOnce(record); rows(root)[0].props.onClick(); await settle()
    expect(rows(root)[0].props.draggable).toBe(true)
    state.assets = [asset('obstacle', { available: false, availabilityError: '原件已退役' })]; await settle()
    expect(rows(root)[0].props.draggable).toBe(false); expect(text(rows(root)[0])).toContain('原件不可用')
    expect(rows(root)[0].props.title).toContain('原件已退役')
  })

  it('filters the existing kind catalog and reports the real empty state without placeholders', async () => {
    const { root } = mount({ assets: [asset(), asset('traffic-light')], inline: true })
    all(root, 'select').find(row => row.props['aria-label'] === '制作资产分类')!.props['onUpdate:modelValue']('traffic-light'); await settle()
    expect(rows(root)).toHaveLength(1); expect(text(rows(root)[0])).toContain('traffic-light')
    const empty = mount({ assets: [], inline: true }).root
    expect(rows(empty)).toHaveLength(0); expect(text(empty)).toContain('尚无已登记资产')
  })

  it('aborts exact-version reads when disabled or filtering changes, and ignores stale results', async () => {
    const record = asset('obstacle'), onChoose = vi.fn(); let finish!: (value: ActorAssetRecord) => void
    calls.load.mockImplementation(() => new Promise(resolve => { finish = resolve }))
    const { root, state } = mount({ assets: [record], inline: true, disabled: false, onChoose })
    rows(root)[0].props.onClick(); await settle(); const signal = calls.load.mock.calls[0][2] as AbortSignal
    state.disabled = true; await settle(); expect(signal.aborted).toBe(true)
    finish(record); await settle(); expect(onChoose).not.toHaveBeenCalled(); expect(rows(root)[0].props.draggable).toBe(false)
    state.disabled = false; await settle(); rows(root)[0].props.onClick(); await settle()
    const secondSignal = calls.load.mock.calls[1][2] as AbortSignal
    all(root, 'input')[0].props['onUpdate:modelValue']('changed'); await settle(); expect(secondSignal.aborted).toBe(true)
    finish(record); await settle(); expect(onChoose).not.toHaveBeenCalled()
  })

  it('rejects mismatched or no-longer-ready readback and never closes an inline region on Escape', async () => {
    const record = asset('obstacle'), onChoose = vi.fn(), onClose = vi.fn(), { root } = mount({ assets: [record], inline: true, onChoose, onClose })
    calls.load.mockResolvedValueOnce({ ...record, version: 1 }); rows(root)[0].props.onClick(); await settle()
    expect(text(root)).toContain('身份或版本与选择不一致'); expect(onChoose).not.toHaveBeenCalled()
    calls.load.mockResolvedValueOnce({ ...record, placementReady: false, frameError: '坐标已撤销' }); rows(root)[0].props.onClick(); await settle()
    expect(onChoose).not.toHaveBeenCalled(); expect(rows(root)[0].props.draggable).toBe(false)
    all(root, 'div')[0].props.onKeydown({ key: 'Escape' }); expect(onClose).not.toHaveBeenCalled()
  })
})
