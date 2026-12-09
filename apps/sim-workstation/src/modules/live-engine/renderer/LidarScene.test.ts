import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { BufferAttribute } from 'three'
import { LidarScene } from './LidarScene.js'

vi.mock('three', async importOriginal => ({
  ...await importOriginal<typeof import('three')>(),
  WebGLRenderer: class {
    domElement = document.createElement('canvas')
    render = vi.fn()
    setPixelRatio() {}
    getPixelRatio() { return 1 }
    setClearColor() {}
    setSize() {}
    dispose() {}
  },
}))
vi.mock('three/addons/loaders/GLTFLoader.js', () => ({ GLTFLoader: class { load() {} } }))

const pose = (x: number) => ({ location: { x, y: 0, z: 0 }, rotation: { pitch: 0, roll: 0, yaw: 0 } })
const callbacks = new Map<number, FrameRequestCallback>()
let scene: LidarScene, elapsed: number, sequence: number
function frame(time: number) {
  elapsed = time
  const pending = [...callbacks.values()]
  callbacks.clear()
  pending.forEach(callback => callback(time))
}

beforeEach(() => {
  elapsed = sequence = 0
  vi.spyOn(performance, 'now').mockImplementation(() => elapsed)
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    const id = ++sequence
    callbacks.set(id, callback)
    return id
  })
  vi.stubGlobal('cancelAnimationFrame', (id: number) => callbacks.delete(id))
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const container = document.createElement('div')
  Object.defineProperties(container, { clientWidth: { value: 640 }, clientHeight: { value: 360 } })
  scene = new LidarScene(container)
  frame(0)
})
afterEach(() => {
  scene.dispose()
  callbacks.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('coalesces point, actor, map, camera, size and overlay updates and sleeps when idle', () => {
  expect(scene.renderer.render).toHaveBeenCalledTimes(1)
  frame(16)
  expect(scene.renderer.render).toHaveBeenCalledTimes(1)
  const cloud = {
    positions: new Float32Array([4, 3, 2]), colors: new Float32Array([.5, .2, .1]),
    emphasis: new Float32Array([1]), count: 1, hasIntensity: true,
  }
  scene.setCloud(cloud)
  scene.setEgoVisible(true)
  scene.setPointSize(2.5)
  scene.setRoad(null)
  scene.setActors([], pose(0))
  scene.setOverlayVisible(false)
  scene.resetView('top')
  scene.resize()
  expect(callbacks.size).toBe(1)
  frame(32)
  expect(scene.renderer.render).toHaveBeenCalledTimes(2)
  for (const value of Object.values(scene.cloud.geometry.attributes)) {
    const attribute = value as BufferAttribute
    expect(attribute.updateRanges).toEqual([{ start: 0, count: cloud.count * attribute.itemSize }])
  }
  expect(scene.cloud.geometry.drawRange.count).toBe(1)
  expect(callbacks.size).toBe(0)
  scene.controls.dispatchEvent({ type: 'change' })
  frame(48)
  expect(scene.renderer.render).toHaveBeenCalledTimes(3)
})

it('renders at display cadence through the last measured pose and holds it until a new measurement', () => {
  scene.setAnchorPose(pose(0), 0)
  scene.setPoseSamples([{ t: 0, ego: pose(0) }, { t: .1, ego: pose(10) }])
  for (const ms of [25, 50, 75, 100]) {
    expect(callbacks.size).toBe(1)
    frame(ms)
    expect(scene.renderer.domElement.dataset.worldOffset).toBe(`0.000,${(ms / 10).toFixed(3)}`)
  }
  expect(callbacks.size).toBe(0)
  expect(scene.renderer.render).toHaveBeenCalledTimes(5)
  frame(200)
  expect(scene.renderer.render).toHaveBeenCalledTimes(5)
  scene.setAnchorPose(null)
  frame(216)
  expect(scene.renderer.domElement.dataset.worldOffset).toBe('0,0')
  expect(scene.renderer.render).toHaveBeenCalledTimes(6)
})

it('cancels queued GPU work on context loss or disposal', () => {
  scene.resize()
  scene.renderer.domElement.dispatchEvent(new Event('webglcontextlost', { cancelable: true }))
  expect(callbacks.size).toBe(0)
  scene.resize()
  frame(16)
  expect(scene.renderer.render).toHaveBeenCalledTimes(1)
  scene.dispose()
  scene.dispose()
  expect(callbacks.size).toBe(0)
})
