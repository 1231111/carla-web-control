import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../../../api'
import { useWorkstationStore } from './workstation'
import { useSimulationStore } from '../../simulation/stores/simulation'
import type { EnvironmentDraft } from '../../simulation/models/scene'
import { buildObjectTree, findTreeNode } from '../models/objectTree'
import type { ObjectTreeNode } from '../models/objectTree'
import { fakeRunState, fakeScenarioDetail } from '../../../test-helpers'
import { confirmDialog } from '../../../shared/components/confirm'

vi.mock('../../../shared/components/confirm', () => ({
  confirmDialog: vi.fn(async () => true),
}))

// vi.mock 工厂被提升：工厂内不得引用顶层变量，只能就地构造 mock。
vi.mock('../../../api', () => ({
  api: {
    getEngineStatus: vi.fn(),
    connect: vi.fn(),
    startRun: vi.fn(),
    getRunState: vi.fn(),
    disconnect: vi.fn(),
    pauseRun: vi.fn(),
    resumeRun: vi.fn(),
    stopRun: vi.fn(),
    stepRun: vi.fn(),
    restartRun: vi.fn(),
    setEnvironment: vi.fn(),
    setVehicleControl: vi.fn(),
    listScenarios: vi.fn(),
    getScenario: vi.fn(),
    createScenario: vi.fn(),
    updateScenario: vi.fn(),
    validateScenario: vi.fn(),
    listScenarioVersions: vi.fn(),
    getScenarioVersion: vi.fn(),
    publishScenarioVersion: vi.fn(),
    importScenario: vi.fn(),
    exportScenario: vi.fn(),
  },
  RunWsClient: class {
    onSnapshot: unknown = null
    onStatus: unknown = null
    connect = vi.fn()
    close = vi.fn()
  },
}))

const npcNode = { id: 'npc-npc-1', label: 'sedan npc-1', kind: 'npc' as const, entityId: 'npc-1' }

describe('useWorkstationStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('初始状态：未保存更改为 false，默认面板宽度/场景名/版本符合 P03 基准', () => {
    const ws = useWorkstationStore()
    expect(ws.dirty).toBe(false)
    expect(ws.treeWidth).toBe(18)
    expect(ws.propsWidth).toBe(24)
    expect(ws.driverWidth).toBe(62)
    expect(ws.bottomHeight).toBe(220)
    expect(ws.bottomTab).toBe('run')
    expect(ws.tool).toBe('select')
    expect(ws.sceneName).toBe('Urban Intersection')
    expect(ws.sceneVersion).toBe('v1')
    expect(ws.selectedNodeId).toBe('ego')
  })

  it('markDirty 只置脏位，不改版本号', () => {
    const ws = useWorkstationStore()
    ws.markDirty()
    expect(ws.dirty).toBe(true)
    expect(ws.sceneVersion).toBe('v1')
  })

  it('saveScene（新建）：POST 创建后清脏、记下 savedScenarioId 与后端版本号', async () => {
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-1', version: 3 }))
    const ws = useWorkstationStore()
    ws.markDirty()
    const ok = await ws.saveScene()
    expect(ok).toBe(true)
    expect(api.createScenario).toHaveBeenCalledTimes(1)
    expect(api.createScenario).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'Urban Intersection', engine: 'DEMO' }),
    )
    expect(ws.dirty).toBe(false)
    expect(ws.savedScenarioId).toBe('sc-1')
    expect(ws.sceneVersion).toBe('v3')
  })

  it('saveScene（已保存过）：走 PUT 更新，不新建', async () => {
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-9', version: 1 }))
    vi.mocked(api.updateScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-9', version: 2 }))
    const ws = useWorkstationStore()
    await ws.saveScene()
    ws.markDirty()
    const ok = await ws.saveScene()
    expect(ok).toBe(true)
    expect(api.updateScenario).toHaveBeenCalledWith('sc-9', expect.anything())
    expect(api.createScenario).toHaveBeenCalledTimes(1)
    expect(ws.sceneVersion).toBe('v2')
  })

  it('saveScene 失败：dirty 保留、saveError 有内容', async () => {
    vi.mocked(api.createScenario).mockRejectedValue(new Error('500 Server Error'))
    const ws = useWorkstationStore()
    ws.markDirty()
    const ok = await ws.saveScene()
    expect(ok).toBe(false)
    expect(ws.dirty).toBe(true)
    expect(ws.saveError).toContain('500')
  })

  it('selectNode：选中 NPC 节点对象后同步选择状态（无视图实例也不崩）', () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    ws.selectNode(npcNode)
    expect(ws.selectedNodeId).toBe('npc-npc-1')
    expect(ws.selectedEntityId).toBe('npc-1')
  })

  it('selectNode(null) 清空选择；未知节点 id 时实体为 null', () => {
    const ws = useWorkstationStore()
    ws.selectNode(npcNode)
    expect(ws.selectedEntityId).toBe('npc-1')
    ws.selectNode(null)
    expect(ws.selectedNodeId).toBeNull()
    expect(ws.selectedEntityId).toBeNull()
    ws.selectNode({ id: 'no-such-node', label: '', kind: 'category' })
    expect(ws.selectedNodeId).toBe('no-such-node')
    expect(ws.selectedEntityId).toBeNull()
  })

  it('toggleNpcVisibility：两次切换都返回 true（隐藏→显示）；锁定后返回 false', () => {
    const ws = useWorkstationStore()
    expect(ws.toggleNpcVisibility('npc-1')).toBe(true)
    expect(ws.hiddenNpcIds.has('npc-1')).toBe(true)
    expect(ws.toggleNpcVisibility('npc-1')).toBe(true)
    expect(ws.hiddenNpcIds.has('npc-1')).toBe(false)
    ws.lockedIds.add('npc-2')
    expect(ws.toggleNpcVisibility('npc-2')).toBe(false)
  })

  it('toggleLock：锁定后再次点击解锁', () => {
    const ws = useWorkstationStore()
    ws.toggleLock('npc-1')
    expect(ws.lockedIds.has('npc-1')).toBe(true)
    ws.toggleLock('npc-1')
    expect(ws.lockedIds.size).toBe(0)
  })

  it('locateSelected：无状态时返回 false；有 NPC 时返回 true', () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    ws.selectedNodeId = 'npc-npc-1'
    expect(ws.locateSelected()).toBe(false)
    sim.state = fakeRunState()
    expect(ws.locateSelected()).toBe(true)
  })

  it('P06 多选：单击单选、Ctrl 切换、Shift 范围框选（锚点为上次点击）', () => {
    const ws = useWorkstationStore()
    const flat = ['map', 'ego', 'cat-npc', 'npc-npc-1', 'npc-npc-2', 'cat-sensor']
    ws.toggleNodeSelection('npc-npc-1', { ctrl: false, shift: false }, flat)
    expect([...ws.selectedNodeIds]).toEqual(['npc-npc-1'])
    expect(ws.selectedNodeId).toBe('npc-npc-1')
    ws.toggleNodeSelection('npc-npc-2', { ctrl: true, shift: false }, flat)
    expect([...ws.selectedNodeIds].sort()).toEqual(['npc-npc-1', 'npc-npc-2'])
    ws.toggleNodeSelection('npc-npc-1', { ctrl: true, shift: false }, flat)
    expect([...ws.selectedNodeIds]).toEqual(['npc-npc-2'])
    // Ctrl 切换会把该节点设为锚点，所以 Shift 从锚点 npc-npc-1 框选到 cat-sensor
    ws.toggleNodeSelection('cat-sensor', { ctrl: false, shift: true }, flat)
    expect([...ws.selectedNodeIds].sort()).toEqual(['cat-sensor', 'npc-npc-1', 'npc-npc-2'])
    expect(ws.selectedNodeId).toBe('cat-sensor')
  })

  it('P06 多选：Shift 无锚点时退化为单选', () => {
    const ws = useWorkstationStore()
    ws.toggleNodeSelection('ego', { ctrl: false, shift: true }, ['map', 'ego'])
    expect([...ws.selectedNodeIds]).toEqual(['ego'])
  })

  it('P06 selectNode 同步多选集合与主选', () => {
    const ws = useWorkstationStore()
    ws.selectNode(npcNode)
    expect([...ws.selectedNodeIds]).toEqual(['npc-npc-1'])
    expect(ws.multiAnchorId).toBe('npc-npc-1')
    ws.selectEntity('ego')
    expect([...ws.selectedNodeIds]).toEqual(['ego'])
  })

  it('P06 applyRename：写草稿并标脏；空名拒绝', () => {
    const ws = useWorkstationStore()
    expect(ws.applyRename('npc-npc-1', '头车')).toBe(true)
    expect(ws.draftNames.get('npc-npc-1')).toBe('头车')
    expect(ws.dirty).toBe(true)
    expect(ws.applyRename('npc-npc-1', '   ')).toBe(false)
  })

  it('P06 deleteNodes：确认后进草稿、置脏、选中迁移；取消则不改', async () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    vi.mocked(confirmDialog).mockResolvedValue(true)
    const tree = buildObjectTree(sim.state, { hiddenNpcIds: ws.hiddenNpcIds, lockedIds: ws.lockedIds }, { isCarla: false, routeSet: false })
    const target = findTreeNode(tree, 'npc-npc-1')!
    ws.selectNode(target)
    const ok = await ws.deleteNodes([target], 'cat-npc')
    expect(ok).toBe(true)
    expect(ws.draftDeletedIds.has('npc-npc-1')).toBe(true)
    expect(ws.dirty).toBe(true)
    expect(ws.selectedNodeId).toBe('cat-npc')
    expect(confirmDialog).toHaveBeenCalled()

    vi.mocked(confirmDialog).mockResolvedValueOnce(false)
    const ok2 = await ws.deleteNodes([findTreeNode(tree, 'npc-npc-2')!], 'cat-npc')
    expect(ok2).toBe(false)
    expect(ws.draftDeletedIds.has('npc-npc-2')).toBe(false)
  })

  it('P06 deleteNodes：删除车辆后清掉指向它的传感器换挂记录', async () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    vi.mocked(confirmDialog).mockResolvedValue(true)
    ws.remountSensor('sensor-lidar', 'npc-1')
    expect(ws.draftSensorMounts.get('sensor-lidar')).toBe('npc-1')
    const tree = buildObjectTree(sim.state, { hiddenNpcIds: ws.hiddenNpcIds, lockedIds: ws.lockedIds }, { isCarla: false, routeSet: false })
    const target = findTreeNode(tree, 'npc-npc-1')!
    const ok = await ws.deleteNodes([target], 'cat-npc')
    expect(ok).toBe(true)
    expect(ws.draftSensorMounts.has('sensor-lidar')).toBe(false)
  })

  it('P06 deleteNodes：不可删节点（自车）直接拒绝，不弹窗', async () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    const ok = await ws.deleteNodes([{ id: 'ego', label: '自车', kind: 'ego' }], null)
    expect(ok).toBe(false)
    expect(confirmDialog).not.toHaveBeenCalled()
  })

  it('P06 reorderSiblings / remountSensor：写草稿并标脏', () => {
    const ws = useWorkstationStore()
    ws.reorderSiblings('cat-npc', ['npc-npc-2', 'npc-npc-1'])
    expect(ws.draftOrder.get('cat-npc')).toEqual(['npc-npc-2', 'npc-npc-1'])
    ws.remountSensor('sensor-lidar', 'npc-1')
    expect(ws.draftSensorMounts.get('sensor-lidar')).toBe('npc-1')
    expect(ws.dirty).toBe(true)
  })

  it('P06 batchSetNpcVisibility：锁定车辆跳过；batchSetLock 批量锁定', () => {
    const ws = useWorkstationStore()
    ws.lockedIds.add('npc-2')
    const res = ws.batchSetNpcVisibility(['npc-1', 'npc-2'], false)
    expect(res.applied).toEqual(['npc-1'])
    expect(res.skippedLocked).toEqual(['npc-2'])
    expect(ws.hiddenNpcIds.has('npc-1')).toBe(true)
    ws.batchSetLock(['npc-1', 'npc-2'], true)
    expect(ws.lockedIds.has('npc-1')).toBe(true)
    ws.batchSetLock(['npc-1'], false)
    expect(ws.lockedIds.has('npc-1')).toBe(false)
  })

  it('P06 toSnapshotOverlays：树节点空间草稿翻译为快照空间', () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    const tree = buildObjectTree(sim.state, { hiddenNpcIds: ws.hiddenNpcIds, lockedIds: ws.lockedIds }, { isCarla: false, routeSet: false })
    ws.draftDeletedIds = new Set(['npc-npc-1'])
    ws.draftOrder = new Map([['cat-npc', ['npc-npc-2', 'npc-npc-1']]])
    ws.draftSensorMounts = new Map([['sensor-lidar', 'npc-1']])
    const overlays = ws.toSnapshotOverlays(tree)
    expect(overlays.deletedEntityIds).toEqual(['npc-1'])
    expect(overlays.trafficOrder).toEqual(['npc-2', 'npc-1'])
    expect(overlays.sensorMounts?.get('sensor-lidar-ego')).toBe('npc-1')
  })

  it('P06 getSceneEditState：返回当前场景名/地图/环境/交通参数', () => {
    const ws = useWorkstationStore()
    const state = ws.getSceneEditState()
    expect(state.name).toBe('Urban Intersection')
    expect(state.mapId).toBe('Town03')
    expect(state.traffic.npcCount).toBe(14)
  })
})

describe('P07 编辑工具', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('executeMove：移动 NPC 入栈，undo 回实时位姿，redo 再移动', () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    expect(ws.executeMove('npc-1', { x: 20, y: 5, yawDeg: 10 })).toBe(true)
    expect(ws.draftPoses.get('npc-1')).toEqual({ x: 20, y: 5, yawDeg: 10 })
    expect(ws.dirty).toBe(true)
    expect(ws.canUndo).toBe(true)
    expect(ws.historyEntries).toHaveLength(1)
    expect(ws.historyEntries[0].kind).toBe('move')
    expect(ws.undo()).toBe(true)
    expect(ws.draftPoses.has('npc-1')).toBe(false)
    // 撤销后回到实时位姿（fakeRunState：npc-1 在 (10, 2)，yaw 0.1 rad ≈ 5.73°）。
    expect(ws.getDraftPose('npc-1')?.x).toBe(10)
    expect(ws.getDraftPose('npc-1')?.y).toBe(2)
    expect(ws.getDraftPose('npc-1')?.yawDeg).toBeCloseTo(5.73, 1)
    expect(ws.canRedo).toBe(true)
    expect(ws.redo()).toBe(true)
    expect(ws.draftPoses.get('npc-1')).toEqual({ x: 20, y: 5, yawDeg: 10 })
  })

  it('executeMove：超出 ±100 m 边界拒绝，不入栈、不标脏', () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    expect(ws.executeMove('npc-1', { x: 150, y: 0 })).toBe(false)
    expect(ws.executeMove('npc-1', { x: 0, y: -100.5 })).toBe(false)
    expect(ws.draftPoses.has('npc-1')).toBe(false)
    expect(ws.canUndo).toBe(false)
    expect(ws.dirty).toBe(false)
  })

  it('executeMove：位姿未变不入栈', () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    expect(ws.executeMove('npc-1', { x: 10, y: 2 })).toBe(true)
    expect(ws.canUndo).toBe(false)
    expect(ws.historyEntries).toHaveLength(0)
  })

  it('executeRotate：只改朝向，undo 恢复', () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    expect(ws.executeRotate('npc-2', 90)).toBe(true)
    expect(ws.draftPoses.get('npc-2')).toEqual({ x: -8, y: -3, yawDeg: 90 })
    expect(ws.historyEntries[0].kind).toBe('rotate')
    ws.undo()
    expect(ws.draftPoses.has('npc-2')).toBe(false)
    expect(ws.getDraftPose('npc-2')?.yawDeg).toBeCloseTo(177.6, 1)
    ws.redo()
    expect(ws.draftPoses.get('npc-2')?.yawDeg).toBe(90)
  })

  it('executeMove/rotate：无实时状态时返回 false', () => {
    const ws = useWorkstationStore()
    expect(ws.executeMove('npc-1', { x: 1, y: 1 })).toBe(false)
    expect(ws.executeRotate('npc-1', 45)).toBe(false)
  })

  it('commitGizmoDrag：移动提交 / 未移动不提交 / 超出边界拒绝', () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    const from = { x: 10, y: 2, yawDeg: 5.73 }
    expect(ws.commitGizmoDrag('npc-1', from, { x: 12, y: 3, yawDeg: 5.73 }).ok).toBe(true)
    expect(ws.draftPoses.get('npc-1')).toEqual({ x: 12, y: 3, yawDeg: 5.73 })
    expect(ws.commitGizmoDrag('npc-1', from, null)).toEqual({ ok: false, reason: 'unchanged' })
    expect(ws.commitGizmoDrag('npc-1', from, null, 'out-of-bounds')).toEqual({
      ok: false,
      reason: 'out-of-bounds',
    })
    expect(ws.historyEntries).toHaveLength(1)
  })

  it('P06 重命名进命令栈：undo 恢复原名，redo 再改名', () => {
    const ws = useWorkstationStore()
    expect(ws.applyRename('npc-npc-1', '新名字')).toBe(true)
    expect(ws.draftNames.get('npc-npc-1')).toBe('新名字')
    expect(ws.historyEntries[0].kind).toBe('rename')
    ws.undo()
    expect(ws.draftNames.has('npc-npc-1')).toBe(false)
    ws.redo()
    expect(ws.draftNames.get('npc-npc-1')).toBe('新名字')
  })

  it('P06 删除进命令栈：undo 恢复删除集与选中', async () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    ws.selectNodeById('npc-npc-1')
    const ok = await ws.deleteNodes([npcNode], 'ego')
    expect(ok).toBe(true)
    expect(ws.draftDeletedIds.has('npc-npc-1')).toBe(true)
    expect(ws.selectedNodeId).toBe('ego')
    expect(ws.historyEntries[0].kind).toBe('delete')
    ws.undo()
    expect(ws.draftDeletedIds.has('npc-npc-1')).toBe(false)
    expect(ws.selectedNodeId).toBe('npc-npc-1')
    ws.redo()
    expect(ws.draftDeletedIds.has('npc-npc-1')).toBe(true)
  })

  it('P06 排序与换挂进命令栈：undo 恢复', () => {
    const ws = useWorkstationStore()
    ws.reorderSiblings('cat-npc', ['npc-npc-2', 'npc-npc-1'])
    expect(ws.draftOrder.get('cat-npc')).toEqual(['npc-npc-2', 'npc-npc-1'])
    ws.remountSensor('sensor-lidar', 'npc-1')
    expect(ws.draftSensorMounts.get('sensor-lidar')).toBe('npc-1')
    expect(ws.historyEntries.map((h) => h.kind)).toEqual(['reorder', 'remount'])
    ws.undo()
    expect(ws.draftSensorMounts.has('sensor-lidar')).toBe(false)
    ws.undo()
    expect(ws.draftOrder.has('cat-npc')).toBe(false)
    ws.redo()
    expect(ws.draftOrder.get('cat-npc')).toEqual(['npc-npc-2', 'npc-npc-1'])
  })

  it('jumpToHistory：点击历史回到任意一步（撤销与重做双向）', () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    ws.executeMove('npc-1', { x: 20, y: 5, yawDeg: 10 })
    ws.executeRotate('npc-2', 90)
    ws.applyRename('npc-npc-1', '新名字')
    expect(ws.historyEntries).toHaveLength(3)
    expect(ws.jumpToHistory(1)).toBe(1)
    expect(ws.draftPoses.has('npc-1')).toBe(true)
    expect(ws.draftPoses.has('npc-2')).toBe(false)
    expect(ws.draftNames.has('npc-npc-1')).toBe(false)
    expect(ws.historyEntries.map((h) => h.state)).toEqual(['done', 'undone', 'undone'])
    expect(ws.jumpToHistory(3)).toBe(3)
    expect(ws.draftPoses.has('npc-2')).toBe(true)
    expect(ws.draftNames.get('npc-npc-1')).toBe('新名字')
    expect(ws.jumpToHistory(0)).toBe(0)
    expect(ws.draftPoses.size).toBe(0)
    expect(ws.draftNames.size).toBe(0)
  })

  it('测量：两点距离，第三点重新开始，离开工具清除，不进 Undo 栈', () => {
    const ws = useWorkstationStore()
    ws.setTool('measure')
    ws.addMeasurePoint({ x: 0, y: 0 })
    expect(ws.measureDistance).toBeNull()
    expect(ws.measureText).toContain('起点')
    ws.addMeasurePoint({ x: 3, y: 4 })
    expect(ws.measureDistance).toBe(5)
    expect(ws.measureText).toContain('5.00 m')
    ws.addMeasurePoint({ x: 10, y: 10 })
    expect(ws.measurePoints).toEqual([{ x: 10, y: 10 }])
    expect(ws.measureDistance).toBeNull()
    expect(ws.canUndo).toBe(false)
    ws.setTool('select')
    expect(ws.measurePoints).toEqual([])
  })

  it('setTool：无视图实例时不抛错；Esc 路径（setTool select）清测量点', () => {
    const ws = useWorkstationStore()
    expect(() => ws.setTool('move')).not.toThrow()
    expect(ws.tool).toBe('move')
    ws.setTool('measure')
    ws.addMeasurePoint({ x: 0, y: 0 })
    ws.setTool('select')
    expect(ws.tool).toBe('select')
    expect(ws.measurePoints).toEqual([])
  })

  it('undo/redo 空栈返回 false，不抛错', () => {
    const ws = useWorkstationStore()
    expect(ws.undo()).toBe(false)
    expect(ws.redo()).toBe(false)
    expect(ws.jumpToHistory(0)).toBe(0)
  })
})

describe('P08 车辆编辑', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  function setupLive() {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    return { sim, ws }
  }

  it('vehicleEditFor：自车返回合并默认值 + 实时动力学模型（默认 kinematic）', () => {
    const { ws } = setupLive()
    const view = ws.vehicleEditFor('ego')
    expect(view).not.toBeNull()
    expect(view?.model).toBe('ferrari-488')
    expect(view?.behavior).toBe('cruise')
    expect(view?.routeId).toBeNull()
    expect(view?.dynamics?.massKg).toBe(1500)
    expect(view?.dynamics?.wheelbaseM).toBe(2.8)
    expect(view?.dynamics?.lfM).toBe(1.2)
    expect(view?.dynamicsModel).toBe('kinematic')
    expect(view?.isDraft).toBe(false)
  })

  it('vehicleEditFor：NPC 返回 dynamics null（动力学不适用），未知 id 返回 null', () => {
    const { ws } = setupLive()
    const view = ws.vehicleEditFor('npc-1')
    expect(view?.model).toBe('sedan')
    expect(view?.dynamics).toBeNull()
    expect(ws.vehicleEditFor('no-such-vehicle')).toBeNull()
  })

  it('applyVehicleEdit：有效模型更换写入草稿、入栈、标脏；撤销恢复', () => {
    const { ws } = setupLive()
    const res = ws.applyVehicleEdit('npc-1', { model: 'suv' }, '更换车辆模型')
    expect(res.ok).toBe(true)
    expect(ws.vehicleEditFor('npc-1')?.model).toBe('suv')
    expect(ws.canUndo).toBe(true)
    expect(ws.dirty).toBe(true)
    expect(ws.undo()).toBe(true)
    expect(ws.vehicleEditFor('npc-1')?.model).toBe('sedan')
  })

  it('applyVehicleEdit：无效模型/行为/路线拒绝，不入栈、不改草稿', () => {
    const { ws } = setupLive()
    expect(ws.applyVehicleEdit('npc-1', { model: 'tesla-model3' }, '更换').ok).toBe(false)
    expect(ws.applyVehicleEdit('npc-1', { behavior: 'fly' }, '设置').ok).toBe(false)
    expect(ws.applyVehicleEdit('npc-1', { routeId: 'route-404' }, '设置').ok).toBe(false)
    expect(ws.canUndo).toBe(false)
    expect(ws.vehicleEditFor('npc-1')?.model).toBe('sedan')
  })

  it('applyVehicleEdit：动力学只对自车有效；NPC 传 dynamics 直接拒绝', () => {
    const { ws } = setupLive()
    expect(ws.applyVehicleEdit('npc-1', { dynamics: { massKg: 2000 } }, '设置').ok).toBe(false)
    const res = ws.applyVehicleEdit('ego', { dynamics: { massKg: 2000 } }, '设置质量')
    expect(res.ok).toBe(true)
    expect(ws.vehicleEditFor('ego')?.dynamics?.massKg).toBe(2000)
    // 其余字段仍为默认值（合并，非覆盖）。
    expect(ws.vehicleEditFor('ego')?.dynamics?.wheelbaseM).toBe(2.8)
  })

  it('applyVehicleEdit：非法动力学值拒绝；前/后轴距之和错拒绝', () => {
    const { ws } = setupLive()
    expect(ws.applyVehicleEdit('ego', { dynamics: { massKg: 0 } }, '设置').ok).toBe(false)
    expect(ws.applyVehicleEdit('ego', { dynamics: { lfM: 1.2, lrM: 1.7 } }, '设置').ok).toBe(
      false,
    )
    // 被拒的编辑不入栈。
    expect(ws.canUndo).toBe(false)
    expect(ws.applyVehicleEdit('ego', { dynamics: { lfM: 1.0, lrM: 1.8 } }, '设置').ok).toBe(
      true,
    )
    // 有效编辑入栈；撤销后回到默认（lf 1.2 / lr 1.6）。
    expect(ws.canUndo).toBe(true)
    expect(ws.vehicleEditFor('ego')?.dynamics?.lfM).toBe(1.0)
    expect(ws.vehicleEditFor('ego')?.dynamics?.lrM).toBe(1.8)
    expect(ws.undo()).toBe(true)
    expect(ws.vehicleEditFor('ego')?.dynamics?.lfM).toBe(1.2)
    expect(ws.vehicleEditFor('ego')?.dynamics?.lrM).toBe(1.6)
  })

  it('applyVehicleEdit：动力学模型切换写入草稿', () => {
    const { ws } = setupLive()
    const res = ws.applyVehicleEdit('ego', { dynamics: { dynamicsModel: 'bicycle' } }, '切换')
    expect(res.ok).toBe(true)
    expect(ws.vehicleEditFor('ego')?.dynamicsModel).toBe('bicycle')
    expect(ws.undo()).toBe(true)
    expect(ws.vehicleEditFor('ego')?.dynamicsModel).toBe('kinematic')
  })

  // ---- P10：环境编辑（走命令，可撤销；下发经 fake dispatch 记录） ----
  it('applyEnvironmentEdit：有效编辑下发、入栈、标脏；撤销恢复旧环境', () => {
    const { sim, ws } = setupLive()
    const dispatched: Array<Partial<EnvironmentDraft>> = []
    const dispatch = async (patch: Partial<EnvironmentDraft>) => {
      dispatched.push(patch)
      sim.env = { ...sim.env, ...patch }
    }
    const before = { ...sim.env }
    const res = ws.applyEnvironmentEdit({ weather: 'rain', rain: 0.5 }, dispatch, '环境：天气改为雨')
    expect(res.ok).toBe(true)
    expect(sim.env.weather).toBe('rain')
    expect(sim.env.rain).toBe(0.5)
    expect(dispatched).toHaveLength(1)
    expect(ws.canUndo).toBe(true)
    expect(ws.dirty).toBe(true)
    expect(ws.undo()).toBe(true)
    expect(sim.env.weather).toBe(before.weather)
    expect(sim.env.rain).toBe(before.rain)
    expect(dispatched).toHaveLength(2)
    expect(ws.redo()).toBe(true)
    expect(sim.env.weather).toBe('rain')
  })

  it('applyEnvironmentEdit：非法值拒绝，不入栈、不下发', () => {
    const { sim, ws } = setupLive()
    const dispatched: Array<Partial<EnvironmentDraft>> = []
    const dispatch = async (patch: Partial<EnvironmentDraft>) => {
      dispatched.push(patch)
      sim.env = { ...sim.env, ...patch }
    }
    expect(ws.applyEnvironmentEdit({ friction: 5 }, dispatch, '设置').ok).toBe(false)
    expect(ws.applyEnvironmentEdit({ clockTime: '25:00' }, dispatch, '设置').ok).toBe(false)
    expect(ws.applyEnvironmentEdit({ weather: 'x' }, dispatch, '设置').ok).toBe(false)
    expect(ws.canUndo).toBe(false)
    expect(dispatched).toHaveLength(0)
    expect(sim.env.friction).toBe(0.8)
  })

  it('applyEnvironmentEdit：时刻派生时段（时刻优先）；显式时段获胜', () => {
    const { sim, ws } = setupLive()
    const dispatch = async (patch: Partial<EnvironmentDraft>) => {
      sim.env = { ...sim.env, ...patch }
    }
    ws.applyEnvironmentEdit({ clockTime: '06:00' }, dispatch, '环境：时刻改为 06:00')
    expect(sim.env.timeOfDay).toBe('dawn')
    ws.applyEnvironmentEdit({ clockTime: '22:30' }, dispatch, '环境：时刻改为 22:30')
    expect(sim.env.timeOfDay).toBe('night')
    // 显式时段不被派生覆盖。
    ws.applyEnvironmentEdit({ timeOfDay: 'day' }, dispatch, '环境：时段改为日间')
    expect(sim.env.timeOfDay).toBe('day')
    // 时刻已设时改光照仍由时刻派生（时刻优先，A74）；清除时刻后由光照派生。
    ws.applyEnvironmentEdit({ lighting: 'dusk' }, dispatch, '环境：光照改为黄昏')
    expect(sim.env.timeOfDay).toBe('night')
    ws.applyEnvironmentEdit({ clockTime: null }, dispatch, '环境：清除时刻')
    expect(sim.env.clockTime).toBeNull()
    expect(sim.env.timeOfDay).toBe('dusk')
    ws.applyEnvironmentEdit({ lighting: 'dusk' }, dispatch, '环境：光照改为黄昏')
    expect(sim.env.timeOfDay).toBe('dusk')
  })

  it('applyEnvironmentEdit：清空时刻不回退旧值', () => {
    const { sim, ws } = setupLive()
    const dispatch = async (patch: Partial<EnvironmentDraft>) => {
      sim.env = { ...sim.env, ...patch }
    }
    ws.applyEnvironmentEdit({ clockTime: '06:00' }, dispatch, '环境：时刻改为 06:00')
    expect(sim.env.clockTime).toBe('06:00')
    ws.applyEnvironmentEdit({ clockTime: null }, dispatch, '环境：清除时刻')
    expect(sim.env.clockTime).toBeNull()
  })

  it('applyVehicleEdit：清空字段恢复默认值（undefined 不覆盖默认）', () => {
    const { ws } = setupLive()
    ws.applyVehicleEdit('ego', { dynamics: { massKg: 2000 } }, '设置')
    expect(ws.vehicleEditFor('ego')?.dynamics?.massKg).toBe(2000)
    const res = ws.applyVehicleEdit(
      'ego',
      { dynamics: { massKg: undefined } },
      '恢复质量默认值',
    )
    expect(res.ok).toBe(true)
    expect(ws.vehicleEditFor('ego')?.dynamics?.massKg).toBe(1500)
  })

  it('addDraftVehicle：创建草稿车辆并选中；撤销移除；重做恢复', () => {
    const { ws } = setupLive()
    const res = ws.addDraftVehicle('suv')
    expect(res.ok).toBe(true)
    expect(res.id).toMatch(/^draft-npc-\d+$/)
    const entry = ws.getDraftVehicle(res.id!)
    expect(entry?.model).toBe('suv')
    expect(entry?.pose).toEqual({ x: 15, y: 3.5, z: 0, yaw: 90 })
    expect(ws.selectedNodeId).toBe(res.id)
    expect(ws.vehicleEditFor(res.id!)?.isDraft).toBe(true)
    expect(ws.undo()).toBe(true)
    expect(ws.getDraftVehicle(res.id!)).toBeNull()
    expect(ws.redo()).toBe(true)
    expect(ws.getDraftVehicle(res.id!)?.model).toBe('suv')
  })

  it('addDraftVehicle：自车模型拒绝（自车只能有一个）', () => {
    const { ws } = setupLive()
    expect(ws.addDraftVehicle('ferrari-488').ok).toBe(false)
    expect(ws.addDraftVehicle('no-such-model').ok).toBe(false)
    expect(ws.draftAddedVehicles.size).toBe(0)
    expect(ws.canUndo).toBe(false)
  })

  it('removeDraftVehicle：删除草稿车辆；撤销恢复；不存在返回 false', () => {
    const { ws } = setupLive()
    const { id } = ws.addDraftVehicle('van')
    expect(ws.removeDraftVehicle(id!)).toBe(true)
    expect(ws.getDraftVehicle(id!)).toBeNull()
    expect(ws.undo()).toBe(true)
    expect(ws.getDraftVehicle(id!)?.model).toBe('van')
    expect(ws.removeDraftVehicle('draft-npc-404')).toBe(false)
  })

  it('updateDraftVehiclePose：边界内通过、边界外拒绝；撤销恢复', () => {
    const { ws } = setupLive()
    const { id } = ws.addDraftVehicle('sedan')
    expect(ws.updateDraftVehiclePose(id!, { x: 100, y: -100, yawDeg: 180 }).ok).toBe(true)
    expect(ws.getDraftVehicle(id!)?.pose.x).toBe(100)
    expect(ws.updateDraftVehiclePose(id!, { x: 101, y: 0 }).ok).toBe(false)
    expect(ws.getDraftVehicle(id!)?.pose.x).toBe(100)
    expect(ws.updateDraftVehiclePose(id!, { x: 0, y: 0, yawDeg: 181 }).ok).toBe(false)
    expect(ws.undo()).toBe(true)
    expect(ws.getDraftVehicle(id!)?.pose).toEqual({ x: 15, y: 3.5, z: 0, yaw: 90 })
  })
})

describe('P09 交通参与者', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  function setupLive() {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState({
      participants: [
        {
          id: 'ped-1', kind: 'pedestrian', model: 'adult',
          x: 12, y: 3.5, yaw: 180, speed: 1.2, behavior: 'crossing',
          active: false, finished: false, waypointIndex: 0, triggerType: 'time',
        },
        {
          id: 'bike-1', kind: 'cyclist', model: 'standard',
          x: 20, y: -3.5, yaw: 180, speed: 3, behavior: 'cruise',
          active: true, finished: false, waypointIndex: 1, triggerType: 'time',
        },
      ],
    })
    return { sim, ws }
  }

  it('participantEditFor：实时参与者返回有效视图；未知 id 返回 null', () => {
    const { ws } = setupLive()
    const view = ws.participantEditFor('ped-1')
    expect(view).not.toBeNull()
    expect(view?.kind).toBe('pedestrian')
    expect(view?.model).toBe('adult')
    expect(view?.speedMps).toBe(1.2)
    expect(view?.behavior).toBe('crossing')
    expect(view?.isDraft).toBe(false)
    // 非本会话启动的 Run：轨迹未知（空）、触发为立即启动，不编造。
    expect(view?.trajectory).toEqual([])
    expect(view?.trigger).toEqual({ type: 'none' })
    expect(ws.participantEditFor('no-such-participant')).toBeNull()
  })

  it('applyParticipantEdit：行人超速拒绝，不入栈、不改草稿', () => {
    const { ws } = setupLive()
    expect(ws.applyParticipantEdit('ped-1', { speedMps: 5 }, '设置速度').ok).toBe(false)
    expect(ws.canUndo).toBe(false)
    expect(ws.participantEditFor('ped-1')?.speedMps).toBe(1.2)
  })

  it('applyParticipantEdit：合法速度/行为/模型写入草稿、入栈、标脏；撤销恢复', () => {
    const { ws } = setupLive()
    expect(ws.applyParticipantEdit('ped-1', { speedMps: 2.5 }, '设置速度').ok).toBe(true)
    expect(ws.participantEditFor('ped-1')?.speedMps).toBe(2.5)
    expect(ws.canUndo).toBe(true)
    expect(ws.dirty).toBe(true)
    expect(ws.undo()).toBe(true)
    expect(ws.participantEditFor('ped-1')?.speedMps).toBe(1.2)
    // 自行车上限 10：10 通过，10.01 拒绝。
    expect(ws.applyParticipantEdit('bike-1', { speedMps: 10 }, '设置速度').ok).toBe(true)
    expect(ws.applyParticipantEdit('bike-1', { speedMps: 10.01 }, '设置速度').ok).toBe(false)
  })

  it('applyParticipantEdit：坏触发拒绝；合法触发写入', () => {
    const { ws } = setupLive()
    expect(ws.applyParticipantEdit('ped-1', { trigger: { type: 'voice' } }, '设置触发').ok).toBe(false)
    expect(ws.applyParticipantEdit('ped-1', { trigger: { type: 'time', atSeconds: -1 } }, '设置触发').ok).toBe(false)
    expect(
      ws.applyParticipantEdit('ped-1', { trigger: { type: 'distance', withinM: 8, entityId: 'ego' } }, '设置触发').ok,
    ).toBe(true)
    expect(ws.participantEditFor('ped-1')?.trigger).toEqual({ type: 'distance', withinM: 8, entityId: 'ego' })
  })

  it('applyParticipantEdit：模型须匹配种类；行为枚举外拒绝', () => {
    const { ws } = setupLive()
    expect(ws.applyParticipantEdit('ped-1', { model: 'standard' }, '更换模型').ok).toBe(false)
    expect(ws.applyParticipantEdit('ped-1', { model: 'child' }, '更换模型').ok).toBe(true)
    expect(ws.applyParticipantEdit('ped-1', { behavior: 'fly' }, '设置行为').ok).toBe(false)
  })

  it('addDraftParticipant：创建草稿行人并选中；默认轨迹/触发正确；撤销移除；重做恢复', () => {
    const { ws } = setupLive()
    const res = ws.addDraftParticipant('pedestrian', 'adult')
    expect(res.ok).toBe(true)
    expect(res.id?.startsWith('draft-ped-')).toBe(true)
    expect(ws.selectedNodeId).toBe(res.id)
    const entry = ws.getDraftParticipant(res.id!)
    expect(entry?.pose).toEqual({ x: 12, y: 3.5, z: 0, yaw: 180 })
    expect(entry?.trajectory).toHaveLength(2)
    expect(entry?.trigger).toEqual({ type: 'time', atSeconds: 5 })
    expect(ws.participantEditFor(res.id!)?.isDraft).toBe(true)
    expect(ws.undo()).toBe(true)
    expect(ws.getDraftParticipant(res.id!)).toBeNull()
    expect(ws.redo()).toBe(true)
    expect(ws.getDraftParticipant(res.id!)?.model).toBe('adult')
  })

  it('addDraftParticipant：模型与种类不匹配拒绝', () => {
    const { ws } = setupLive()
    expect(ws.addDraftParticipant('pedestrian', 'standard').ok).toBe(false)
    expect(ws.addDraftParticipant('cyclist', 'adult').ok).toBe(false)
    expect(ws.draftAddedParticipants.size).toBe(0)
    expect(ws.canUndo).toBe(false)
  })

  it('removeDraftParticipant：删除草稿参与者；撤销恢复；不存在返回 false', () => {
    const { ws } = setupLive()
    const { id } = ws.addDraftParticipant('cyclist', 'electric')
    expect(ws.removeDraftParticipant(id!)).toBe(true)
    expect(ws.getDraftParticipant(id!)).toBeNull()
    expect(ws.undo()).toBe(true)
    expect(ws.getDraftParticipant(id!)?.model).toBe('electric')
    expect(ws.removeDraftParticipant('draft-ped-404')).toBe(false)
  })

  it('updateDraftParticipantPose：边界内通过、边界外拒绝；撤销恢复', () => {
    const { ws } = setupLive()
    const { id } = ws.addDraftParticipant('pedestrian', 'child')
    expect(ws.updateDraftParticipantPose(id!, { x: 100, y: -100, yawDeg: 180 }).ok).toBe(true)
    expect(ws.getDraftParticipant(id!)?.pose.x).toBe(100)
    expect(ws.updateDraftParticipantPose(id!, { x: 101, y: 0 }).ok).toBe(false)
    expect(ws.getDraftParticipant(id!)?.pose.x).toBe(100)
    expect(ws.undo()).toBe(true)
    expect(ws.getDraftParticipant(id!)?.pose).toEqual({ x: 12, y: 3.5, z: 0, yaw: 180 })
  })

  it('轨迹航点：增/删/排序走命令；越界航点拒绝；可撤销', () => {
    const { ws } = setupLive()
    const { id } = ws.addDraftParticipant('pedestrian', 'adult')
    expect(ws.addParticipantWaypoint(id!)).toEqual({ ok: true })
    expect(ws.participantEditFor(id!)?.trajectory).toHaveLength(3)
    expect(ws.moveParticipantWaypoint(id!, 2, -1).ok).toBe(true)
    expect(ws.removeParticipantWaypoint(id!, 0).ok).toBe(true)
    expect(ws.participantEditFor(id!)?.trajectory).toHaveLength(2)
    expect(ws.removeParticipantWaypoint(id!, 99).ok).toBe(false)
    // 越界航点：直接改轨迹数组应被拒绝。
    const bad = ws.participantEditFor(id!)!.trajectory.map((w) => ({ ...w }))
    bad[0] = { x: 150, y: 0, z: 0 }
    expect(ws.applyParticipantEdit(id!, { trajectory: bad }, '设置轨迹').ok).toBe(false)
    expect(ws.undo()).toBe(true) // 撤销删除
    expect(ws.participantEditFor(id!)?.trajectory).toHaveLength(3)
  })

  it('selectEntity：行人/自行车 id 映射到 ped-/bike- 节点；getDraftPose 覆盖参与者', () => {
    const { ws } = setupLive()
    ws.selectEntity('ped-1')
    expect(ws.selectedNodeId).toBe('ped-ped-1')
    ws.selectEntity('bike-1')
    expect(ws.selectedNodeId).toBe('bike-bike-1')
    // 实时参与者 yaw 是度（A69），getDraftPose 不做弧度换算。
    expect(ws.getDraftPose('ped-1')).toEqual({ x: 12, y: 3.5, yawDeg: 180 })
    expect(ws.getDraftPose('bike-1')).toEqual({ x: 20, y: -3.5, yawDeg: 180 })
    // 定位：行人/自行车可定位。
    expect(ws.locateSelected()).toBe(true)
  })

  it('draftParticipantsForRun：草稿新增 + 实时参与者的草稿编辑合并；无编辑的实时参与者不带入', () => {
    const { ws } = setupLive()
    const { id } = ws.addDraftParticipant('pedestrian', 'adult')
    ws.applyParticipantEdit('bike-1', { speedMps: 5 }, '设置速度')
    const out = ws.draftParticipantsForRun()
    expect(out.map((p) => p.id).sort()).toEqual([id, 'bike-1'].sort())
    const bike = out.find((p) => p.id === 'bike-1')!
    expect(bike.speedMps).toBe(5)
    // bike-1 非本会话启动：轨迹为空（静止）、触发为立即启动。
    expect(bike.trajectory).toEqual([])
    expect(bike.trigger).toEqual({ type: 'none' })
  })

  it('draftParticipantsForRun：上次发送的配置是下次编辑的重建基底（轨迹/触发不丢失）', () => {
    const { ws } = setupLive()
    const { id } = ws.addDraftParticipant('pedestrian', 'adult')
    // 第一次发送：记录配置。
    const first = ws.draftParticipantsForRun()
    expect(first).toHaveLength(1)
    // 模拟新 Run：该参与者已进入实时状态；随后草稿被删（只剩实时参与者）。
    const sim = useSimulationStore()
    sim.state = fakeRunState({
      participants: [
        {
          id: id!, kind: 'pedestrian', model: 'adult',
          x: 12, y: 3.5, yaw: 180, speed: 1.2, behavior: 'crossing',
          active: true, finished: false, waypointIndex: 1, triggerType: 'time',
        },
      ],
    })
    expect(ws.removeDraftParticipant(id!)).toBe(true)
    // 只改速度：重建配置时轨迹与触发应来自上次发送，不丢失。
    ws.applyParticipantEdit(id!, { speedMps: 2 }, '设置速度')
    const second = ws.draftParticipantsForRun()
    expect(second).toHaveLength(1)
    expect(second[0].speedMps).toBe(2)
    expect(second[0].trajectory).toHaveLength(2)
    expect(second[0].trigger).toEqual({ type: 'time', atSeconds: 5 })
  })

  it('对象树：实时参与者出现在行人/非机动车分类中，计数正确', () => {
    const { sim, ws } = setupLive()
    const tree = buildObjectTree(sim.state, { hiddenNpcIds: new Set(), lockedIds: new Set() }, { isCarla: false, routeSet: false })
    const ped = tree.find((n) => n.id === 'cat-pedestrian')!
    expect(ped.label).toContain('行人（1）')
    expect(ped.children?.map((c) => c.id)).toContain('ped-ped-1')
    const bike = tree.find((n) => n.id === 'cat-bicycle')!
    expect(bike.label).toContain('非机动车（1）')
    expect(bike.children?.map((c) => c.id)).toContain('bike-bike-1')
    // 参与者节点可删（P06 规则）、可同类排序。
    const node = ped.children![0] as ObjectTreeNode
    expect(node.kind).toBe('pedestrian')
    expect(node.entityId).toBe('ped-1')
  })

  it('对象树：无参与者时显示“暂无”占位，不造假实体', () => {
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    const tree = buildObjectTree(sim.state, { hiddenNpcIds: new Set(), lockedIds: new Set() }, { isCarla: false, routeSet: false })
    expect(tree.find((n) => n.id === 'cat-pedestrian')!.label).toContain('行人（0）')
    expect(tree.find((n) => n.id === 'cat-bicycle')!.label).toContain('非机动车（0）')
  })
})

describe('P11 传感器编辑', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  function setup() {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    return { ws, sim }
  }

  it('sensorSuite：默认套件 4 个传感器（camera/lidar/radar/gnss）', () => {
    const { ws } = setup()
    expect(ws.sensorSuite().map((s) => s.type)).toEqual(['camera', 'lidar', 'radar', 'gnss'])
  })

  it('applySensorEdit：合法改参入栈，undo 恢复、redo 重做', () => {
    const { ws } = setup()
    const res = ws.applySensorEdit('sensor-lidar-ego', { position: { x: 1.5 } }, '设置挂载位置 X')
    expect(res.ok).toBe(true)
    expect(ws.sensorEditFor('sensor-lidar-ego')?.position?.x).toBe(1.5)
    expect(ws.dirty).toBe(true)
    ws.undo()
    expect(ws.sensorEditFor('sensor-lidar-ego')?.position?.x).toBe(0)
    ws.redo()
    expect(ws.sensorEditFor('sensor-lidar-ego')?.position?.x).toBe(1.5)
  })

  it('applySensorEdit：非法值拒绝、不入栈、不改草稿', () => {
    const { ws } = setup()
    const res = ws.applySensorEdit('sensor-lidar-ego', { position: { x: 200 } }, '设置挂载位置 X')
    expect(res.ok).toBe(false)
    expect(res.error).toContain('must be between -100 and 100')
    expect(ws.sensorEditFor('sensor-lidar-ego')?.position?.x).toBe(0)
    expect(ws.canUndo).toBe(false)
  })

  it('applySensorEdit：挂载到未知实体拒绝；挂到 NPC 与场景固定点通过', () => {
    const { ws } = setup()
    expect(ws.applySensorEdit('sensor-lidar-ego', { mountEntityId: 'no-such' }, '换挂').ok).toBe(false)
    expect(ws.applySensorEdit('sensor-lidar-ego', { mountEntityId: 'npc-1' }, '换挂').ok).toBe(true)
    expect(ws.sensorEditFor('sensor-lidar-ego')?.mountEntityId).toBe('npc-1')
    expect(ws.applySensorEdit('sensor-lidar-ego', { mountEntityId: 'scene' }, '换挂').ok).toBe(true)
    expect(ws.sensorEditFor('sensor-lidar-ego')?.mountEntityId).toBe('scene')
  })

  it('applySensorEdit：标定非法拒绝，草稿标定不变', () => {
    const { ws } = setup()
    const res = ws.applySensorEdit('sensor-camera-ego', { calibration: { focalLengthPx: 50 } }, '设置标定')
    expect(res.ok).toBe(false)
    expect(ws.sensorEditFor('sensor-camera-ego')?.calibration).toEqual({})
  })

  it('applySensorEdit：找不到的传感器拒绝', () => {
    const { ws } = setup()
    expect(ws.applySensorEdit('sensor-nope', { frequencyHz: 20 }, '改参').ok).toBe(false)
  })

  it('addDraftSensor/removeDraftSensor：新增 IMU 进套件，删除后消失，均可撤销', () => {
    const { ws } = setup()
    const sensor = ws.addDraftSensor('imu')
    expect(sensor.type).toBe('imu')
    expect(ws.sensorSuite().some((s) => s.id === sensor.id)).toBe(true)
    expect(ws.sensorEditFor(sensor.id)?.frequencyHz).toBe(100)
    ws.undo()
    expect(ws.sensorSuite().some((s) => s.id === sensor.id)).toBe(false)
    ws.redo()
    expect(ws.sensorSuite().some((s) => s.id === sensor.id)).toBe(true)
    expect(ws.removeDraftSensor(sensor.id)).toBe(true)
    expect(ws.sensorSuite().some((s) => s.id === sensor.id)).toBe(false)
    // 默认套件传感器不可直接删（走对象树删除流程）。
    expect(ws.removeDraftSensor('sensor-lidar-ego')).toBe(false)
  })

  it('sensorEntityForNode：sensor-<type> 与草稿节点 id 都能解析', () => {
    const { ws } = setup()
    expect(ws.sensorEntityForNode('sensor-lidar')?.id).toBe('sensor-lidar-ego')
    expect(ws.sensorEntityForNode('sensor-gnss')?.type).toBe('gnss')
    const added = ws.addDraftSensor('ultrasonic')
    expect(ws.sensorEntityForNode(added.id)?.id).toBe(added.id)
    expect(ws.sensorEntityForNode('sensor-nope')).toBeNull()
  })

  it('refreshSensorMountMarkers：无视口时不崩；有视口时按套件推送，换挂后重新推送', () => {
    const { ws, sim } = setup()
    expect(() => ws.refreshSensorMountMarkers()).not.toThrow()
    const calls: unknown[] = []
    sim.registerDriver({
      setSensorMountMarkers: (specs: unknown) => { calls.push(specs) },
      // runEditCommand 会同步草稿位姿到视口，假视口须提供这两个方法。
      clearDraftPoses: () => {},
      setDraftPose: () => {},
    } as never)
    ws.refreshSensorMountMarkers()
    expect(calls).toHaveLength(1)
    expect((calls[0] as Array<{ mountEntityId: string }>).map((s) => s.mountEntityId))
      .toEqual(['ego', 'ego', 'ego', 'ego'])
    ws.applySensorEdit('sensor-lidar-ego', { mountEntityId: 'npc-1' }, '换挂')
    expect(calls).toHaveLength(2)
    expect((calls[1] as Array<{ mountEntityId: string }>)[1].mountEntityId).toBe('npc-1')
  })

  it('toSnapshotOverlays：传感器编辑与新增传感器进覆盖层', () => {
    const { ws, sim } = setup()
    const tree = buildObjectTree(sim.state, { hiddenNpcIds: ws.hiddenNpcIds, lockedIds: ws.lockedIds }, { isCarla: false, routeSet: false })
    ws.applySensorEdit('sensor-lidar-ego', { position: { x: 1.5 }, calibration: { channels: 64 } }, '改 LiDAR')
    const added = ws.addDraftSensor('imu')
    const overlays = ws.toSnapshotOverlays(tree)
    expect(overlays.sensorEdits?.get('sensor-lidar-ego')?.position?.x).toBe(1.5)
    expect(overlays.sensorEdits?.get('sensor-lidar-ego')?.calibration).toEqual({ channels: 64 })
    expect(overlays.addedSensors?.map((s) => s.id)).toContain(added.id)
  })
})

describe('P12 场景保存', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  function setupP12() {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    return { ws, sim }
  }

  it('saveScene：下发完整快照（重命名/位姿/车辆编辑已合并），成功清脏', async () => {
    const { ws } = setupP12()
    ws.applyRename('ego', '主车改名')
    ws.draftPoses = new Map([['ego', { x: 1, y: 2, yawDeg: 45 }]])
    expect(ws.applyVehicleEdit('ego', { model: 'ferrari-488' }, '换模型').ok).toBe(true)
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-1', version: 1 }))
    const ok = await ws.saveScene()
    expect(ok).toBe(true)
    expect(api.createScenario).toHaveBeenCalledTimes(1)
    const input = vi.mocked(api.createScenario).mock.calls[0][0] as unknown as Record<string, unknown>
    const snapshot = input.snapshot as {
      schemaVersion: string
      egoVehicle: { name?: string; model: string; pose: { x: number } }
    }
    expect(snapshot.schemaVersion).toBe('1.0')
    expect(snapshot.egoVehicle.name).toBe('主车改名')
    expect(snapshot.egoVehicle.pose.x).toBe(1)
    expect(snapshot.egoVehicle.model).toBe('ferrari-488')
    expect(ws.dirty).toBe(false)
    expect(ws.savedScenarioId).toBe('sc-1')
  })

  it('saveScene：前端校验失败（mapId 为空）→ 拒绝保存、脏位保留、后端未调用', async () => {
    const { ws } = setupP12()
    ws.mapId = ''
    ws.markDirty()
    const ok = await ws.saveScene()
    expect(ok).toBe(false)
    expect(api.createScenario).not.toHaveBeenCalled()
    expect(ws.dirty).toBe(true)
    expect(ws.validationIssues.map((i) => i.field)).toContain('map.mapId')
    expect(ws.saveError).toContain('校验失败')
  })

  it('saveSceneAs：新建场景（新 id、v1），原场景 id 被替换', async () => {
    const { ws } = setupP12()
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-1', version: 1 }))
    await ws.saveScene()
    expect(ws.savedScenarioId).toBe('sc-1')
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-2', version: 1 }))
    const ok = await ws.saveSceneAs('副本场景')
    expect(ok).toBe(true)
    expect(api.createScenario).toHaveBeenCalledTimes(2)
    expect(ws.savedScenarioId).toBe('sc-2')
    expect(ws.sceneName).toBe('副本场景')
    expect(ws.sceneVersion).toBe('v1')
    expect(ws.dirty).toBe(false)
  })

  it('saveSceneAs：空名称拒绝，不调用后端', async () => {
    const { ws } = setupP12()
    const ok = await ws.saveSceneAs('   ')
    expect(ok).toBe(false)
    expect(api.createScenario).not.toHaveBeenCalled()
    expect(ws.saveError).toContain('不能为空')
  })

  it('loadScenario：应用快照、清草稿、还原重命名；失败保留当前编辑', async () => {
    const { ws } = setupP12()
    ws.applyRename('ego', '旧名字')
    ws.draftPoses = new Map([['ego', { x: 9, y: 9 }]])
    const snap = JSON.parse(JSON.stringify(fakeScenarioDetail().snapshot)) as Record<string, unknown>
    ;(snap.egoVehicle as Record<string, unknown>).name = '载入的车'
    vi.mocked(api.getScenario).mockResolvedValue(
      fakeScenarioDetail({ id: 'sc-2', name: '载入场景', version: 2, snapshot: snap as never }),
    )
    const ok = await ws.loadScenario('sc-2')
    expect(ok).toBe(true)
    expect(ws.sceneName).toBe('载入场景')
    expect(ws.sceneVersion).toBe('v2')
    expect(ws.savedScenarioId).toBe('sc-2')
    expect(ws.dirty).toBe(false)
    expect(ws.draftNames.get('ego')).toBe('载入的车')
    expect(ws.draftPoses.size).toBe(0)
    expect(ws.canUndo).toBe(false)

    // 失败路径：后端抛错，当前编辑不动。
    ws.applyRename('ego', '失败后仍在')
    ws.markDirty()
    vi.mocked(api.getScenario).mockRejectedValue(new Error('404 Not Found'))
    const failed = await ws.loadScenario('sc-missing')
    expect(failed).toBe(false)
    expect(ws.dirty).toBe(true)
    expect(ws.draftNames.get('ego')).toBe('失败后仍在')
    expect(ws.saveError).toContain('404')
  })

  it('restoreVersion：从版本快照恢复为工作草稿，版本本身不动', async () => {
    const { ws } = setupP12()
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-1', version: 1 }))
    await ws.saveScene()
    const versionSnap = JSON.parse(JSON.stringify(fakeScenarioDetail().snapshot)) as Record<string, unknown>
    ;(versionSnap.egoVehicle as Record<string, unknown>).name = '版本里的车'
    vi.mocked(api.getScenarioVersion).mockResolvedValue({
      id: 'ver-1',
      scenarioId: 'sc-1',
      version: 'v1',
      mapId: 'Town03',
      snapshot: versionSnap as never,
      validationStatus: 'valid',
      createdAt: '2026-12-01T00:00:00Z',
      createdBy: 'user',
    })
    vi.mocked(api.getScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-1', version: 1 }))
    const ok = await ws.restoreVersion('ver-1')
    expect(ok).toBe(true)
    expect(ws.draftNames.get('ego')).toBe('版本里的车')
    // 恢复即改动：工作草稿与已保存状态不同，须标脏（否则退出会丢恢复）。
    expect(ws.dirty).toBe(true)
    expect(api.getScenarioVersion).toHaveBeenCalledWith('sc-1', 'ver-1')
  })

  it('importScenarioFile：非法 JSON / 含 waypoints 的快照拒绝；合法文件导入并打开', async () => {
    const { ws } = setupP12()
    const bad = await ws.importScenarioFile(new File(['{oops'], 'bad.json', { type: 'application/json' }))
    expect(bad).toBe(false)
    expect(ws.saveError).toContain('JSON')
    expect(api.importScenario).not.toHaveBeenCalled()

    const snap = JSON.parse(JSON.stringify(fakeScenarioDetail().snapshot)) as Record<string, unknown>
    snap.traffic = [{
      id: 'p1', kind: 'pedestrian', model: 'adult',
      pose: { x: 0, y: 0, z: 0, yaw: 0 }, waypoints: [{ x: 1, y: 2 }],
    }]
    const withWaypoints = new File(
      [JSON.stringify({ ...fakeScenarioDetail(), snapshot: snap })],
      'wp.json', { type: 'application/json' },
    )
    const rejected = await ws.importScenarioFile(withWaypoints)
    expect(rejected).toBe(false)
    expect(ws.validationIssues.map((i) => i.field)).toContain('traffic[0].waypoints')
    expect(api.importScenario).not.toHaveBeenCalled()

    const good = new File(
      [JSON.stringify(fakeScenarioDetail({ id: 'sc-9', name: '导入的场景', version: 1 }))],
      'good.json', { type: 'application/json' },
    )
    vi.mocked(api.importScenario).mockResolvedValue(
      fakeScenarioDetail({ id: 'sc-9', name: '导入的场景', version: 1 }),
    )
    const ok = await ws.importScenarioFile(good)
    expect(ok).toBe(true)
    expect(api.importScenario).toHaveBeenCalledTimes(1)
    expect(ws.sceneName).toBe('导入的场景')
    expect(ws.savedScenarioId).toBe('sc-9')
    expect(ws.dirty).toBe(false)
  })

  it('exportCurrentScenario：无已保存场景时先保存再导出；已有时直接导出', async () => {
    const { ws } = setupP12()
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-1', version: 1 }))
    vi.mocked(api.exportScenario).mockResolvedValue(undefined)
    const ok = await ws.exportCurrentScenario()
    expect(ok).toBe(true)
    expect(api.createScenario).toHaveBeenCalledTimes(1)
    expect(api.exportScenario).toHaveBeenCalledWith('sc-1')

    vi.resetAllMocks()
    vi.mocked(api.exportScenario).mockResolvedValue(undefined)
    const ok2 = await ws.exportCurrentScenario()
    expect(ok2).toBe(true)
    expect(api.createScenario).not.toHaveBeenCalled()
    expect(api.exportScenario).toHaveBeenCalledWith('sc-1')
  })

  it('clearDrafts：清全部草稿与命令历史，选中回自车', () => {
    const { ws } = setupP12()
    ws.applyRename('ego', '改名')
    ws.draftPoses = new Map([['ego', { x: 1, y: 2 }]])
    expect(ws.canUndo).toBe(true)
    ws.clearDrafts()
    expect(ws.canUndo).toBe(false)
    expect(ws.draftNames.size).toBe(0)
    expect(ws.draftPoses.size).toBe(0)
    expect(ws.selectedNodeId).toBe('ego')
  })

  it('buildSaveSnapshot：草稿参与者进快照 traffic', () => {
    const { ws } = setupP12()
    const added = ws.addDraftParticipant('pedestrian', 'adult')
    expect(added.ok).toBe(true)
    const snap = ws.buildSaveSnapshot()
    expect(snap.traffic?.some((p) => p.id === added.id)).toBe(true)
    expect(snap.schemaVersion).toBe('1.0')
  })
})
