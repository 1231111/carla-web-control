/**
 * src/modules/simulation/views/viewport-p04.test.ts — P04 Three.js 视口测试。
 *
 * jsdom 无 WebGL：本文件 mock 掉 WebGLRenderer（保留 three 其余真实导出，
 * Raycaster/相机/数学全部走真实 three 代码）与 GLTFLoader（直接走失败回调，
 * 用过程模型兜底），并给 canvas 打一个 2d 上下文桩（道路/建筑纹理用）。
 * 注意：本文件与 viewports.test.ts（无 WebGL 环境、测降级路径）互补，
 * 各自独立 mock，互不影响。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as THREE from 'three'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { DriverView } from './driverView'
import { LidarView } from './lidarView'
import { EntityMap, tagEntity } from '../models/entityMap'
import { FpsStats } from '../models/fpsStats'
import { createSelectionGizmo } from './gizmo'
import { disposeObject3D } from './dispose'
import { useSimulationStore } from '../stores/simulation'
import { useWorkstationStore } from '../../workstation/stores/workstation'
import { fakeRunState } from '../../../test-helpers'
import WorkstationToolbar from '../../workstation/components/WorkstationToolbar.vue'
import WorkstationTopBar from '../../workstation/components/WorkstationTopBar.vue'

vi.mock('three', async (importOriginal) => {
  const actual = await importOriginal<typeof import('three')>()
  class MockWebGLRenderer {
    domElement: HTMLCanvasElement
    autoClear = false
    shadowMap = { enabled: false, type: 0 }
    toneMapping = 0
    toneMappingExposure = 1
    outputColorSpace = ''
    renderCount = 0
    disposed = false
    forceContextLossCalled = false
    setSizeCalls: Array<[number, number, boolean]> = []
    constructor() {
      this.domElement = document.createElement('canvas')
    }
    setPixelRatio() {}
    setSize(w: number, h: number, updateStyle: boolean) {
      this.setSizeCalls.push([w, h, updateStyle])
    }
    setViewport() {}
    setScissor() {}
    setScissorTest() {}
    clear() {}
    render() {
      this.renderCount++
    }
    dispose() {
      this.disposed = true
    }
    forceContextLoss() {
      this.forceContextLossCalled = true
    }
  }
  return { ...actual, WebGLRenderer: MockWebGLRenderer }
})

vi.mock('three/addons/loaders/GLTFLoader.js', () => ({
  GLTFLoader: class {
    load(_url: string, _onLoad: unknown, _onProgress: unknown, onError?: (e: Error) => void) {
      onError?.(new Error('mock: no GLB in tests'))
    }
  },
}))

// vi.mock 工厂被提升：api mock 与 viewports.test.ts / simulation.test.ts 同构。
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
    createScenario: vi.fn(),
    updateScenario: vi.fn(),
    validateScenario: vi.fn(),
  },
  RunWsClient: class {
    onSnapshot: unknown = null
    onStatus: unknown = null
    connect = vi.fn()
    close = vi.fn()
  },
}))

// jsdom canvas 无 2d 上下文：道路/建筑/斑马线纹理绘制需要，打一个吸收式桩。
const ctx2dStub = new Proxy(
  {},
  {
    get: () => () => undefined,
    set: () => true,
  },
)
Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
  value: function (kind: string) {
    return kind === '2d' ? (ctx2dStub as unknown as CanvasRenderingContext2D) : null
  },
  configurable: true,
})

function makeContainer(): HTMLDivElement {
  const div = document.createElement('div')
  document.body.appendChild(div)
  return div
}

describe('EntityMap（实体 ID 映射）', () => {
  it('register/resolve：子 Mesh 沿父链找到根节点标签；无标签返回 null', () => {
    const map = new EntityMap()
    const group = new THREE.Group()
    tagEntity(group, 'npc-1')
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1))
    group.add(mesh)
    map.register('npc-1', group)
    expect(map.resolve(mesh)).toBe('npc-1')
    expect(map.resolve(new THREE.Mesh())).toBeNull()
    expect(map.resolve(null)).toBeNull()
    expect(map.getObject('npc-1')).toBe(group)
    expect(map.size).toBe(1)
    map.unregister('npc-1')
    expect(map.getObject('npc-1')).toBeUndefined()
    expect(map.size).toBe(0)
    map.register('ego', group)
    map.clear()
    expect(map.size).toBe(0)
  })
})

describe('FpsStats（滑动窗口帧率）', () => {
  it('空窗口为 0；60fps 采样均值 60；最慢单帧决定最低值', () => {
    const s = new FpsStats()
    expect(s.avg).toBe(0)
    expect(s.min).toBe(0)
    for (let i = 0; i < 120; i++) s.addSample(1000 / 60)
    expect(s.avg).toBe(60)
    expect(s.min).toBe(60)
    s.addSample(100) // 一帧 100ms
    expect(s.min).toBe(10)
    expect(s.avg).toBeLessThan(60)
  })
  it('忽略 <=0 与 >5s 的异常间隔', () => {
    const s = new FpsStats()
    s.addSample(0)
    s.addSample(-5)
    s.addSample(6000)
    expect(s.samples).toBe(0)
    s.addSample(50)
    expect(s.samples).toBe(1)
    expect(s.avg).toBe(20)
  })
})

describe('createSelectionGizmo（选择 Gizmo）', () => {
  it('三轴箭头 + 中心球；初始隐藏；setPosition/setVisible 生效', () => {
    const gizmo = createSelectionGizmo()
    // 3 轴箭头 + 中心球 + P07 的 4 个轴柄命中体（3 轴圆柱 + 中心球）。
    expect(gizmo.group.children.length).toBe(8)
    expect(gizmo.group.visible).toBe(false)
    gizmo.setPosition(10, 0.1, -5, 2)
    expect(gizmo.group.position.toArray()).toEqual([10, 0.1, -5])
    expect(gizmo.group.scale.x).toBe(2)
    gizmo.setVisible(true)
    expect(gizmo.group.visible).toBe(true)
  })
})

describe('disposeObject3D（逐项释放）', () => {
  it('释放几何体/材质/纹理；sharedGlb 子树跳过', () => {
    const geo = new THREE.BoxGeometry(1, 1, 1)
    const tex = new THREE.CanvasTexture(document.createElement('canvas'))
    const mat = new THREE.MeshStandardMaterial({ map: tex })
    const mesh = new THREE.Mesh(geo, mat)
    const sharedGeo = new THREE.BoxGeometry(2, 2, 2)
    const sharedMat = new THREE.MeshStandardMaterial()
    const sharedMesh = new THREE.Mesh(sharedGeo, sharedMat)
    const sharedGroup = new THREE.Group()
    sharedGroup.userData.sharedGlb = true
    sharedGroup.add(sharedMesh)
    const root = new THREE.Group()
    root.add(mesh, sharedGroup)
    const geoSpy = vi.spyOn(geo, 'dispose')
    const matSpy = vi.spyOn(mat, 'dispose')
    const texSpy = vi.spyOn(tex, 'dispose')
    const sharedGeoSpy = vi.spyOn(sharedGeo, 'dispose')
    const sharedMatSpy = vi.spyOn(sharedMat, 'dispose')
    disposeObject3D(root)
    expect(geoSpy).toHaveBeenCalled()
    expect(matSpy).toHaveBeenCalled()
    expect(texSpy).toHaveBeenCalled()
    expect(sharedGeoSpy).not.toHaveBeenCalled()
    expect(sharedMatSpy).not.toHaveBeenCalled()
    // 幂等：重复调用不抛错
    expect(() => disposeObject3D(root)).not.toThrow()
  })
})

describe('DriverView（Raycaster 选取 / 网格坐标轴 / Dispose）', () => {
  let containers: HTMLDivElement[] = []
  let drivers: DriverView[] = []

  afterEach(() => {
    for (const d of drivers) {
      try {
        d.dispose()
      } catch {
        /* 已释放 */
      }
    }
    drivers = []
    for (const c of containers) c.remove()
    containers = []
  })

  function buildDriver(): DriverView {
    const div = makeContainer()
    containers.push(div)
    const d = new DriverView(div)
    drivers.push(d)
    return d
  }

  function project(driver: DriverView, x: number, y: number, z: number): { x: number; y: number } {
    const cam = (driver as unknown as { camera: THREE.PerspectiveCamera }).camera
    cam.updateMatrixWorld() // mock 渲染器不更新相机矩阵，投影前手动刷新
    const v = new THREE.Vector3(x, y, z).project(cam)
    return { x: v.x, y: v.y }
  }

  it('命中自车与 NPC、未命中返回 null；实体映射完整', () => {
    const d = buildDriver()
    d.setMode('top')
    d.update(fakeRunState())
    ;(d as unknown as { render(): void }).render() // 定位俯视相机
    const egoNdc = project(d, 3.4, 1, -1.3)
    expect(d.pickAt(egoNdc.x, egoNdc.y)).toBe('ego')
    const npcNdc = project(d, 10, 1, -2)
    expect(d.pickAt(npcNdc.x, npcNdc.y)).toBe('npc-1')
    expect(d.pickAt(0.95, 0.95)).toBeNull()
    expect(d.pickAt(Number.NaN, 0)).toBeNull()
    expect(d.entityCount).toBe(3) // ego + 2 NPC
    expect(d.getEntityObject('npc-2')).toBeDefined()
  })

  it('单击触发 pickHandler、拖动不触发；点击 PiP 区域不选取', () => {
    const d = buildDriver()
    d.setMode('top')
    d.update(fakeRunState())
    ;(d as unknown as { render(): void }).render()
    const picks: Array<string | null> = []
    d.setPickHandler((id) => picks.push(id))
    const egoNdc = project(d, 3.4, 1, -1.3)
    const cx = ((egoNdc.x + 1) / 2) * 800
    const cy = ((1 - egoNdc.y) / 2) * 500
    ;(d as unknown as { onPointerDown(e: unknown): void }).onPointerDown({ clientX: cx, clientY: cy, pointerId: 1 })
    ;(d as unknown as { onPointerUp(e: unknown): void }).onPointerUp({ clientX: cx, clientY: cy, pointerId: 1 })
    expect(picks).toEqual(['ego'])
    // 拖动（移动 > 6px）不选取
    ;(d as unknown as { onPointerDown(e: unknown): void }).onPointerDown({ clientX: 400, clientY: 250, pointerId: 1 })
    ;(d as unknown as { onPointerMove(e: unknown): void }).onPointerMove({ clientX: 450, clientY: 250, pointerId: 1 })
    ;(d as unknown as { onPointerUp(e: unknown): void }).onPointerUp({ clientX: 450, clientY: 250, pointerId: 1 })
    expect(picks).toEqual(['ego'])
    // PiP 在右下角（800x500 容器，宽 288 高 162，左上角约 500,12）：点 PiP 不选取
    ;(d as unknown as { onPointerDown(e: unknown): void }).onPointerDown({ clientX: 700, clientY: 50, pointerId: 1 })
    ;(d as unknown as { onPointerUp(e: unknown): void }).onPointerUp({ clientX: 700, clientY: 50, pointerId: 1 })
    expect(picks).toEqual(['ego'])
  })

  it('网格/坐标轴开关；Resize 同步宽高比与渲染尺寸', () => {
    const d = buildDriver()
    expect(d.isGridVisible()).toBe(false)
    expect(d.isAxesVisible()).toBe(false)
    d.setGridVisible(true)
    d.setAxesVisible(true)
    expect(d.isGridVisible()).toBe(true)
    expect(d.isAxesVisible()).toBe(true)
    const div = containers[0]
    Object.defineProperty(div, 'clientWidth', { configurable: true, value: 1200 })
    Object.defineProperty(div, 'clientHeight', { configurable: true, value: 600 })
    const renderer = (d as unknown as { renderer: { setSize: (...args: unknown[]) => void } }).renderer
    const sizeSpy = vi.spyOn(renderer, 'setSize')
    d.refreshSize()
    const cam = (d as unknown as { camera: THREE.PerspectiveCamera }).camera
    expect(cam.aspect).toBeCloseTo(2, 5)
    expect(sizeSpy).toHaveBeenCalledWith(1200, 600, false)
  })

  it('dispose：解绑监听、释放渲染器、移除 DOM、幂等；二次挂载不泄漏', async () => {
    const winAdd = vi.spyOn(window, 'addEventListener')
    const winRemove = vi.spyOn(window, 'removeEventListener')
    const rafSpy = vi.spyOn(globalThis, 'requestAnimationFrame')
    const cancelSpy = vi.spyOn(globalThis, 'cancelAnimationFrame')
    const d1 = buildDriver()
    const canvas1 = containers[0].querySelector('canvas')!
    const canvasRemove = vi.spyOn(canvas1, 'removeEventListener')
    const renderer1 = (d1 as unknown as { renderer: { disposed: boolean; renderCount: number } }).renderer
    const rendersAtDispose = renderer1.renderCount
    d1.dispose()
    expect(renderer1.disposed).toBe(true)
    expect(containers[0].contains(canvas1)).toBe(false)
    expect(winRemove).toHaveBeenCalledWith('resize', expect.any(Function))
    expect(canvasRemove).toHaveBeenCalledWith('pointerdown', expect.any(Function))
    expect(canvasRemove).toHaveBeenCalledWith('pointerup', expect.any(Function))
    expect(canvasRemove).toHaveBeenCalledWith('wheel', expect.any(Function))
    expect(cancelSpy).toHaveBeenCalled()
    expect(rafSpy).toHaveBeenCalled()
    // 幂等：重复 dispose 不抛错、不重复释放
    expect(() => d1.dispose()).not.toThrow()
    // 停止后不再渲染（RAF 已取消）
    await new Promise((r) => setTimeout(r, 120))
    expect(renderer1.renderCount).toBe(rendersAtDispose)
    // 二次挂载：监听成对增减，不累积
    const addsBefore = winAdd.mock.calls.filter((c) => c[0] === 'resize').length
    const removesBefore = winRemove.mock.calls.filter((c) => c[0] === 'resize').length
    const d2 = buildDriver()
    d2.dispose()
    const addsAfter = winAdd.mock.calls.filter((c) => c[0] === 'resize').length
    const removesAfter = winRemove.mock.calls.filter((c) => c[0] === 'resize').length
    expect(addsAfter - addsBefore).toBe(1)
    expect(removesAfter - removesBefore).toBe(1)
    winAdd.mockRestore()
    winRemove.mockRestore()
    rafSpy.mockRestore()
    cancelSpy.mockRestore()
  })

  it('选中实体时 Gizmo 出现并跟随；取消选中隐藏', () => {
    const d = buildDriver()
    d.update(fakeRunState())
    const gizmo = (d as unknown as { gizmo: { group: THREE.Group } }).gizmo
    expect(gizmo.group.visible).toBe(false)
    d.setSelectedEntity('ego')
    d.update(fakeRunState())
    expect(gizmo.group.visible).toBe(true)
    expect(gizmo.group.position.x).toBeCloseTo(3.4, 5)
    expect(gizmo.group.position.z).toBeCloseTo(-1.3, 5)
    d.setSelectedEntity(null)
    d.update(fakeRunState())
    expect(gizmo.group.visible).toBe(false)
  })
})

describe('LidarView（Raycaster 选取 / Dispose）', () => {
  let containers: HTMLDivElement[] = []
  let views: LidarView[] = []

  afterEach(() => {
    for (const v of views) {
      try {
        v.dispose()
      } catch {
        /* 已释放 */
      }
    }
    views = []
    for (const c of containers) c.remove()
    containers = []
  })

  it('命中自车与 NPC 标记、未命中返回 null；dispose 幂等且移除 DOM', () => {
    const div = makeContainer()
    containers.push(div)
    const v = new LidarView(div)
    views.push(v)
    v.update(fakeRunState())
    ;(v as unknown as { render(): void }).render() // 跟随自车定位正交相机
    const cam = (v as unknown as { camera: THREE.OrthographicCamera }).camera
    cam.updateMatrixWorld() // mock 渲染器不更新相机矩阵，投影前手动刷新
    const toNdc = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z).project(cam)
    const egoNdc = toNdc(3.4, 0.6, -1.3)
    expect(v.pickAt(egoNdc.x, egoNdc.y)).toBe('ego')
    const npcNdc = toNdc(10, 0.55, -2)
    expect(v.pickAt(npcNdc.x, npcNdc.y)).toBe('npc-1')
    expect(v.pickAt(0.95, 0.95)).toBeNull()
    expect(v.entityCount).toBe(3)
    const canvas = div.querySelector('canvas')!
    const renderer = (v as unknown as { renderer: { disposed: boolean } }).renderer
    v.dispose()
    expect(renderer.disposed).toBe(true)
    expect(div.contains(canvas)).toBe(false)
    expect(() => v.dispose()).not.toThrow()
  })
})

describe('P04 store 接线（仿真 store / 工作站 store / 工具栏 / 顶栏）', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('setGridVisible/setAxesVisible 转发到驾驶视口；fpsMin 初始 0、fpsLow 初始 false', () => {
    const sim = useSimulationStore()
    const gridFn = vi.fn()
    const axesFn = vi.fn()
    sim.registerDriver({ setGridVisible: gridFn, setAxesVisible: axesFn } as unknown as Parameters<typeof sim.registerDriver>[0])
    sim.setGridVisible(true)
    sim.setAxesVisible(true)
    expect(sim.showGrid).toBe(true)
    expect(sim.showAxes).toBe(true)
    expect(gridFn).toHaveBeenCalledWith(true)
    expect(axesFn).toHaveBeenCalledWith(true)
    expect(sim.fpsMin).toBe(0)
    expect(sim.fpsLow).toBe(false)
  })

  it('selectEntity 与 selectNode 共用选择状态（ego / NPC / null）', () => {
    const ws = useWorkstationStore()
    ws.selectEntity('npc-1')
    expect(ws.selectedNodeId).toBe('npc-npc-1')
    expect(ws.selectedEntityId).toBe('npc-1')
    ws.selectEntity('ego')
    expect(ws.selectedNodeId).toBe('ego')
    expect(ws.selectedEntityId).toBe('ego')
    ws.selectEntity(null)
    expect(ws.selectedNodeId).toBeNull()
    expect(ws.selectedEntityId).toBeNull()
  })

  it('工具栏网格/坐标轴按钮可点击切换（不再禁用）', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const sim = useSimulationStore()
    const wrapper = mount(WorkstationToolbar, { global: { plugins: [pinia] } })
    const findBtn = (label: string) =>
      wrapper.findAll('button').find((b) => b.text().includes(label))!
    expect(findBtn('网格').attributes('disabled')).toBeUndefined()
    await findBtn('网格').trigger('click')
    expect(sim.showGrid).toBe(true)
    await findBtn('网格').trigger('click')
    expect(sim.showGrid).toBe(false)
    await findBtn('坐标轴').trigger('click')
    expect(sim.showAxes).toBe(true)
    wrapper.unmount()
  })

  it('顶栏 FPS 显示均值与最低值；低于 30 显示“偏低”', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const sim = useSimulationStore()
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/', component: { template: '<div/>' } }],
    })
    await router.push('/')
    await router.isReady()
    const wrapper = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    sim.fps = 60
    sim.fpsMin = 42
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('FPS 60')
    expect(wrapper.text()).toContain('min 42')
    expect(wrapper.text()).not.toContain('偏低')
    sim.fps = 20
    sim.fpsMin = 12
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('偏低')
    wrapper.unmount()
  })
})

describe('P11 传感器挂载标记', () => {
  let containers: HTMLDivElement[] = []
  let drivers: DriverView[] = []

  afterEach(() => {
    for (const d of drivers) {
      try {
        d.dispose()
      } catch {
        /* 已释放 */
      }
    }
    drivers = []
    for (const c of containers) c.remove()
    containers = []
  })

  function buildDriver(): DriverView {
    const div = makeContainer()
    containers.push(div)
    const d = new DriverView(div)
    drivers.push(d)
    return d
  }

  function mountGroup(d: DriverView): THREE.Group {
    return (d as unknown as { sensorMountGroup: THREE.Group }).sensorMountGroup
  }

  it('场景固定点标记落在世界坐标（Three.js (x, z, -y)）', () => {
    const d = buildDriver()
    d.setSensorMountMarkers([
      { mountEntityId: 'scene', position: { x: 10, y: 20, z: 1.5 }, color: 0x22c55e },
    ])
    const group = mountGroup(d)
    expect(group.visible).toBe(true)
    expect(group.children).toHaveLength(1)
    const mesh = group.children[0] as THREE.Mesh
    expect(mesh.visible).toBe(true)
    expect(mesh.position.x).toBeCloseTo(10)
    expect(mesh.position.y).toBeCloseTo(1.5)
    expect(mesh.position.z).toBeCloseTo(-20)
  })

  it('自车挂载标记跟随自车位姿（ENU 旋转：x 前向、y 左向）', () => {
    const d = buildDriver()
    d.setSensorMountMarkers([
      { mountEntityId: 'ego', position: { x: 1.8, y: 0, z: 1.5 }, color: 0x38bdf8 },
    ])
    // fakeRunState：自车 (3.4, 1.3)，yaw 0.5 rad。
    d.update(fakeRunState())
    const mesh = mountGroup(d).children[0] as THREE.Mesh
    const yaw = 0.5
    expect(mesh.visible).toBe(true)
    expect(mesh.position.x).toBeCloseTo(3.4 + 1.8 * Math.cos(yaw), 5)
    expect(mesh.position.y).toBeCloseTo(1.5)
    expect(mesh.position.z).toBeCloseTo(-(1.3 + 1.8 * Math.sin(yaw)), 5)
  })

  it('左向偏移的挂载点按 yaw 旋转到正确一侧', () => {
    const d = buildDriver()
    d.setSensorMountMarkers([
      { mountEntityId: 'ego', position: { x: 0, y: 1, z: 1.5 }, color: 0x38bdf8 },
    ])
    d.update(fakeRunState())
    const mesh = mountGroup(d).children[0] as THREE.Mesh
    // yaw 0.5：左向 (0, 1) → 世界 (-sin0.5, cos0.5)。
    expect(mesh.position.x).toBeCloseTo(3.4 - Math.sin(0.5), 5)
    expect(mesh.position.z).toBeCloseTo(-(1.3 + Math.cos(0.5)), 5)
  })

  it('挂载实体不存在时标记隐藏；空数组清除标记', () => {
    const d = buildDriver()
    d.setSensorMountMarkers([
      { mountEntityId: 'npc-999', position: { x: 0, y: 0, z: 1.5 }, color: 0xf59e0b },
    ])
    d.update(fakeRunState())
    expect((mountGroup(d).children[0] as THREE.Mesh).visible).toBe(false)
    d.setSensorMountMarkers([])
    expect(mountGroup(d).visible).toBe(false)
    expect(mountGroup(d).children).toHaveLength(0)
  })

  it('选中标记更大（半径 0.45 vs 0.28）', () => {
    const d = buildDriver()
    d.setSensorMountMarkers([
      { mountEntityId: 'scene', position: { x: 0, y: 0, z: 1 }, color: 0x22c55e, selected: true },
      { mountEntityId: 'scene', position: { x: 5, y: 0, z: 1 }, color: 0x22c55e },
    ])
    const group = mountGroup(d)
    const r0 = ((group.children[0] as THREE.Mesh).geometry as THREE.SphereGeometry).parameters.radius
    const r1 = ((group.children[1] as THREE.Mesh).geometry as THREE.SphereGeometry).parameters.radius
    expect(r0).toBeCloseTo(0.45)
    expect(r1).toBeCloseTo(0.28)
  })
})
