import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as THREE from 'three'
import { LidarView, type LidarBinaryFrameMetadata } from './lidarView'
import { fakeRunState } from '../../../test-helpers'

vi.mock('three', async importOriginal => {
  const actual = await importOriginal<typeof import('three')>()
  class WebGLRenderer {
    domElement = document.createElement('canvas')
    render = vi.fn()
    dispose = vi.fn()
    forceContextLoss = vi.fn()
    setPixelRatio() {}
    setSize() {}
  }
  return { ...actual, WebGLRenderer }
})

type Internals = {
  renderer: { render: ReturnType<typeof vi.fn> }
  points: THREE.Points
  externalCloud: THREE.Points<THREE.BufferGeometry, THREE.ShaderMaterial>
  externalData: THREE.InterleavedBuffer
  pendingExternal: { points: Float32Array } | null
  render(): void
}
const metadata = (sequence = 1): LidarBinaryFrameMetadata => ({ sequence, capturedAt: sequence / 10,
  pose: { x: 100, y: 200, z: 2.4, pitch: 0, yaw: 0, roll: 0 } })
const internal = (view: LidarView) => view as unknown as Internals
let views: LidarView[] = []
function create() {
  const container = document.createElement('div')
  Object.defineProperty(container, 'clientWidth', { value: 800 })
  Object.defineProperty(container, 'clientHeight', { value: 600 })
  document.body.appendChild(container)
  const view = new LidarView(container); views.push(view); return view
}
beforeEach(() => {
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
})
afterEach(() => { views.forEach(view => view.dispose()); views = []; document.body.innerHTML = ''; vi.unstubAllGlobals() })

describe('LiDAR binary renderer, full point count and GPU-only transform', () => {
  it('keeps Demo at 4000 points and preallocates external interleaved capacity >=200000', () => {
    const view = create(), v = internal(view)
    expect(v.points.geometry.getAttribute('position').count).toBe(4000)
    expect(view.getExternalStats().capacity).toBeGreaterThanOrEqual(200000)
    const position = v.externalCloud.geometry.getAttribute('position') as THREE.InterleavedBufferAttribute
    const intensity = v.externalCloud.geometry.getAttribute('intensity') as THREE.InterleavedBufferAttribute
    expect(position.itemSize).toBe(3); expect(intensity.itemSize).toBe(1)
    expect(position.data).toBe(intensity.data); expect(position.data.stride).toBe(4)
    expect(position.data.usage).toBe(THREE.DynamicDrawUsage)
    expect(v.externalCloud.frustumCulled).toBe(false)
  })
  it('WebSocket receipt stores the original view; 126842 points upload once at RAF and ACK after submit', () => {
    const view = create(), v = internal(view), input = new Float32Array(126842 * 4)
    input.set([1, 2, 3, 0.7]); input.set([11, 12, 13, 0.3], input.length - 4)
    const consumed = vi.fn(() => expect(v.renderer.render).toHaveBeenCalledTimes(1))
    view.setFrameConsumedHandler(consumed)
    view.setExternalBinaryFrame(input, metadata())
    expect(v.pendingExternal?.points).toBe(input)
    expect(v.externalData.version).toBe(0); expect(view.getExternalStats().uploaded).toBe(0)
    v.render()
    expect(v.externalCloud.geometry.drawRange.count).toBe(126842)
    expect(Array.from(v.externalData.array.subarray(input.length - 4, input.length))).toEqual(Array.from(input.subarray(input.length - 4)))
    expect(v.externalData.version).toBe(1); expect(consumed).toHaveBeenCalledExactlyOnceWith(1)
    const stats = view.getExternalStats()
    expect(stats.received).toBe(1); expect(stats.uploaded).toBe(1); expect(stats.pointCount).toBe(126842)
    expect(stats.cpuSubmitMs).toBeGreaterThanOrEqual(0); expect(stats.cpuSubmitMetric).toContain('not GPU completion')
    v.render(); view.setColorMode('height'); view.setPointSize(3); view.update(fakeRunState()); v.render()
    expect(v.externalData.version).toBe(1); expect(view.getExternalStats().uploaded).toBe(1)
    expect(consumed).toHaveBeenCalledTimes(1)
  })
  it('grows beyond initial capacity without slicing or losing last record, and releases old geometry', () => {
    const view = create(), v = internal(view), input = new Float32Array(230001 * 4)
    input.set([9, 8, 7, 0.5], input.length - 4)
    const dispose = vi.spyOn(v.externalCloud.geometry, 'dispose')
    view.setExternalBinaryFrame(input, metadata(2)); v.render()
    expect(dispose).toHaveBeenCalledOnce()
    expect(view.getExternalStats().capacity).toBeGreaterThanOrEqual(230001)
    expect(v.externalCloud.geometry.drawRange.count).toBe(230001)
    expect(Array.from(v.externalData.array.subarray(input.length - 4, input.length))).toEqual([9, 8, 7, 0.5])
  })
  it('bounded pending slot drops superseded frames explicitly and consumes only latest', () => {
    const view = create(), v = internal(view), ack = vi.fn()
    view.setFrameConsumedHandler(ack)
    for (let sequence = 1; sequence <= 3; sequence++) view.setExternalBinaryFrame(new Float32Array([sequence, 2, 3, 1]), metadata(sequence))
    expect(view.getExternalStats().received).toBe(3)
    expect(view.getExternalStats().droppedPending).toBe(2)
    v.render(); expect(view.getExternalStats().frame).toBe(3); expect(ack).toHaveBeenCalledExactlyOnceWith(3)
  })
  it('sensor CARLA world transform and legacy platform world mapping are constant-size matrices', () => {
    const view = create(), v = internal(view)
    view.setExternalBinaryFrame(new Float32Array([1, 2, 3, 1]), metadata()); v.render()
    const matrix = v.externalCloud.material.uniforms.sensorToThree.value as THREE.Matrix4
    expect(new THREE.Vector3(1, 2, 3).applyMatrix4(matrix).toArray()).toEqual([101, 5.4, 202])
    view.setExternalPoints([[1, 2, 3, 0.5]], 4); v.render()
    expect(new THREE.Vector3(1, 2, 3).applyMatrix4(matrix).toArray()).toEqual([1, 3, -2])
    view.setExternalBinaryFrame(new Float32Array([1, 2, 3, 1]), { sequence: 5, capturedAt: 0.5, transform: [0, 0, 0, 0, 90, 0] }); v.render()
    const transformed = new THREE.Vector3(1, 2, 3).applyMatrix4(matrix)
    expect(transformed.x).toBeCloseTo(-2); expect(transformed.y).toBeCloseTo(3); expect(transformed.z).toBeCloseTo(1)
  })
  it('empty frame clears the old draw range and acknowledges its sequence', () => {
    const view = create(), v = internal(view), ack = vi.fn(); view.setFrameConsumedHandler(ack)
    view.setExternalBinaryFrame(new Float32Array([1, 2, 3, 1]), metadata()); v.render()
    view.setExternalBinaryFrame(new Float32Array(), metadata(2)); v.render()
    expect(v.externalCloud.geometry.drawRange.count).toBe(0)
    expect(view.getExternalStats().pointCount).toBe(0); expect(ack).toHaveBeenLastCalledWith(2)
    view.exitExternalMode(); expect(v.points.visible).toBe(true); expect(v.externalCloud.visible).toBe(false)
    expect(v.points.geometry.drawRange.count).toBe(4000)
  })
  it('CARLA waiting and source reset clear pending points while keeping Demo hidden', () => {
    const view = create(), v = internal(view), ack = vi.fn(); view.setFrameConsumedHandler(ack)
    view.setExternalMode(true)
    expect(v.points.visible).toBe(false); expect(v.externalCloud.geometry.drawRange.count).toBe(0)
    view.setExternalBinaryFrame(new Float32Array([1, 2, 3, 1]), metadata())
    view.clearExternalFrame(); v.render()
    expect(v.pendingExternal).toBeNull(); expect(v.externalCloud.geometry.drawRange.count).toBe(0)
    expect(view.getExternalStats().pointCount).toBe(0); expect(view.isExternalMode).toBe(true)
    expect(v.points.visible).toBe(false); expect(ack).not.toHaveBeenCalled()
    view.setExternalBinaryFrame(new Float32Array(), metadata(2)); v.render()
    expect(ack).toHaveBeenCalledExactlyOnceWith(2)
  })
  it('rejects malformed XYZI/pose without marking a received frame', () => {
    const view = create()
    expect(() => view.setExternalBinaryFrame(new Float32Array(3), metadata())).toThrow('complete')
    expect(() => view.setExternalBinaryFrame(new Float32Array(4), { sequence: 1, capturedAt: 0 })).toThrow('pose')
    expect(view.getExternalStats().received).toBe(0)
  })
  it('preserves entity picking/highlight and disposal while external mode is active', () => {
    const view = create(), v = internal(view), state = fakeRunState()
    view.setExternalBinaryFrame(new Float32Array([1, 2, 3, 1]), metadata()); v.render(); view.update(state)
    expect(view.getEntityObject('ego')).toBeDefined()
    view.setSelectedEntity('ego')
    expect((view.getEntityObject('ego') as THREE.Mesh).scale.x).toBe(1.15)
    const externalDispose = vi.spyOn(v.externalCloud.geometry, 'dispose'), materialDispose = vi.spyOn(v.externalCloud.material, 'dispose')
    view.dispose(); view.dispose()
    expect(externalDispose).toHaveBeenCalledOnce(); expect(materialDispose).toHaveBeenCalledOnce()
    expect(v.pendingExternal).toBeNull()
  })
})
