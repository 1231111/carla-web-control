import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import LiveDrivingViewport from './LiveDrivingViewport.vue'
import LiveSensorPanel from './LiveSensorPanel.vue'
import { fetchDetectionImage } from '../models/presentation/cameraMedia'

vi.mock('../models/presentation/cameraMedia', () => ({ fetchDetectionImage: vi.fn() }))
const media = vi.mocked(fetchDetectionImage)
const rawSensor = (key: string, id: number, values: any, extra = {}) => ({ status: 'live', source: 'carla',
  sensor_id: id, parent_id: 34, generation: 1, received_at: 100, measurement_time: 1, age_ms: 20,
  frame: 10, measured_hz: 10, values, config: { configured_hz: 10 }, ...extra })
function telemetry() {
  return { received_at: 100, sensors: {
    lidar: rawSensor('lidar', 36, { point_count: 126842 }, { config: { channels: 64, rotation_hz: 10, range_m: 120 } }),
    camera: rawSensor('camera', 42, { width: 2560, height: 1440 }),
    radar: rawSensor('radar', 37, { detection_count: 0, returns: [] }),
    gnss: rawSensor('gnss', 38, { longitude_deg: .000893, latitude_deg: -.000057, altitude_m: 0 }),
    imu: rawSensor('imu', 39, { accelerometer_mps2: { x: 0, y: 0, z: 9.81 }, gyroscope_radps: { x: 0, y: 0, z: 0 }, compass_rad: 0 }),
    ultrasonic: rawSensor('ultrasonic', 0, { readings: { FC: { status: 'clear' } }, scan_duration_ms: 1800 },
      { source: 'carla_ray_cast', config: { model: 'geometric_proximity_approximation', range_m: 5, min_range_m: .2, configured_hz: 5 } })
  } }
}
function detection(extra = {}) { return { status: 'live', source: 'onnx', age_ms: 20, camera_id: 42,
  parent_id: 34, generation: 1, image_frame: 10, image_width: 2560, image_height: 1440,
  preview_width: 2560, preview_height: 1440, preview_available: true, preview_frame: 10, configured_hz: 5,
  measured_hz: 4, inference_ms: 45, detections: [{ label: 'car', confidence: .8, bbox: [1000, 500, 1500, 1000] }], ...extra } }
function baseProps() { return { connected: true, statusReceivedAtMs: 0, telemetryReceivedAtMs: 0,
  status: { connected: true, world_id: 101, current_map: 'Town10HD_Opt', status_freshness: { state: 'live', age_ms: 20 },
    ego: { id: 34, speed_kmh: 0, rotation: { yaw: 0 }, control: { steer: .5 }, control_source: 'carla_vehicle_control' } },
  telemetry: telemetry(), sensorFeed: { session: { world_id: 101, ego_id: 34, camera_id: 42, active: true },
    detection: detection(), detectionReceivedAtMs: 0 } } }
let wrappers: ReturnType<typeof mount>[] = []
beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'performance'] })
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, get: () => 800 })
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, get: () => 450 })
  URL.revokeObjectURL = vi.fn()
  media.mockImplementation(async result => ({ url: `blob:frame-${result.frame}`, result, receivedAt: performance.now() }))
})
afterEach(() => { wrappers.forEach(wrapper => wrapper.unmount()); wrappers = []; vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); media.mockReset() })
function tracked(component: any, props: any) { const wrapper = mount(component, { props }); wrappers.push(wrapper); return wrapper }

describe('native Vue driving presentation with offline engine packets', () => {
  it('displays a real same-frame pair, ordinary actors only, zero speed/acceleration and actual right steer', async () => {
    const props = baseProps()
    props.sensorFeed.detection = detection({ detections: [
      { label: 'car', confidence: .8, bbox: [1000,500,1500,1000] },
      { label: 'chair', confidence: .9, bbox: [1000,500,1500,1000] }
    ] })
    const wrapper = tracked(LiveDrivingViewport, props); await flushPromises()
    expect(wrapper.find('.camera-image').attributes('src')).toBe('blob:frame-10')
    expect(wrapper.findAll('.detection-box')).toHaveLength(1)
    expect(wrapper.find('.detection-box').attributes('data-label')).toBe('car')
    expect(wrapper.find('[data-driving-metric="speed"]').text()).toContain('0.0')
    expect(wrapper.find('[data-driving-metric="acceleration"]').text()).toContain('0.00')
    expect(wrapper.find('.steering-rotation').attributes('data-steering-angle')).toBe('67.5')
    expect(wrapper.text()).not.toMatch(/carla/i)
  })
  it('keeps a decoded stale or disconnected image while clearing all boxes, without refetching', async () => {
    const wrapper = tracked(LiveDrivingViewport, baseProps()); await flushPromises()
    expect(wrapper.findAll('.detection-box')).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(2000); await nextTick()
    expect(wrapper.find('.camera-image').exists()).toBe(true)
    expect(wrapper.findAll('.detection-box')).toHaveLength(0)
    expect(wrapper.find('.retained-image').text()).toContain('保留末次真实图像')
    await wrapper.setProps({ connected: false }); await flushPromises()
    expect(wrapper.find('.camera-image').attributes('src')).toBe('blob:frame-10')
    expect(media).toHaveBeenCalledTimes(1)
  })
  it('treats zero detections as a valid image and has no local fake steering fallback', async () => {
    const props = baseProps(); props.sensorFeed.detection = detection({ detections: [] })
    props.status.ego.control_source = 'local'
    const wrapper = tracked(LiveDrivingViewport, props); await flushPromises()
    expect(wrapper.attributes('data-ready')).toBe('true')
    expect(wrapper.findAll('.detection-box')).toHaveLength(0)
    expect(wrapper.find('.steering-instrument').attributes('data-steering-source')).toBe('unavailable')
    expect(wrapper.text()).toContain('等待真实转向控制')
  })
  it('clears old source and rejects a late download after unmount, releasing its blob', async () => {
    let resolve!: (value: any) => void
    media.mockImplementationOnce(() => new Promise(yes => { resolve = yes }))
    const wrapper = tracked(LiveDrivingViewport, baseProps()); await nextTick()
    const call = media.mock.calls[0]!, result = call[0]
    wrapper.unmount(); wrappers = wrappers.filter(value => value !== wrapper)
    expect(call[1].aborted).toBe(true)
    resolve({ url: 'blob:late', result, receivedAt: 0 }); await flushPromises()
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:late')
  })
  it('world/camera replacement clears the retained image and driving readings immediately', async () => {
    const wrapper = tracked(LiveDrivingViewport, baseProps()); await flushPromises()
    const props = baseProps()
    await wrapper.setProps({ connected: false, status: { ...props.status, world_id: 102, ego: { id: 35 } },
      sensorFeed: { session: { world_id: 102, ego_id: 35, camera_id: 43, active: false }, detection: null } })
    await flushPromises()
    expect(wrapper.find('.camera-image').exists()).toBe(false)
    expect(wrapper.find('[data-driving-metric="speed"]').text()).toContain('--')
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:frame-10')
  })
})

describe('native Vue six sensor cards with offline measurements', () => {
  it('renders all six sensors, genuine zero returns, original 2K size, map georeference and approximate ultrasound', () => {
    const wrapper = tracked(LiveSensorPanel, baseProps())
    expect(wrapper.findAll('[data-sensor]')).toHaveLength(6)
    expect(wrapper.find('[data-sensor="camera"]').text()).toContain('2,560 × 1,440')
    expect(wrapper.find('[data-sensor="radar"]').text()).toContain('当前帧无雷达回波')
    expect(wrapper.find('[data-sensor="gnss"]').text()).toContain('0.000893')
    expect(wrapper.find('[data-sensor="gnss"]').text()).toContain('-0.000057')
    expect(wrapper.find('[data-sensor="ultrasonic"]').text()).toContain('>5.0 m')
    expect(wrapper.find('[data-sensor="ultrasonic"]').text()).toContain('非声学物理模型')
    expect(wrapper.text()).not.toMatch(/carla|更新中|已停止更新/)
  })
  it('holds readings for a second and neutral age for three seconds without gap flicker', async () => {
    const wrapper = tracked(LiveSensorPanel, baseProps()), next = telemetry()
    const card = () => wrapper.find('[data-sensor="lidar"]')
    const delay = card().find('.update-delay').text()
    next.sensors.lidar.values.point_count = 126843; next.sensors.lidar.frame = 11
    await vi.advanceTimersByTimeAsync(100)
    await wrapper.setProps({ telemetry: next, telemetryReceivedAtMs: 100 })
    expect(card().text()).toContain('126,842')
    expect(card().find('.update-delay').text()).toBe(delay)
    await vi.advanceTimersByTimeAsync(1000)
    expect(card().text()).toContain('126,843')
    await wrapper.setProps({ connected: false, telemetry: null })
    await vi.advanceTimersByTimeAsync(2000)
    expect(card().text()).toContain('126,843')
    expect(card().find('.update-delay').text()).not.toBe(delay)
    expect(card().attributes('title')).toContain('保留末次真实测量')
  })
  it('sensor generation replacement clears retained values until the new source produces measurement', async () => {
    const wrapper = tracked(LiveSensorPanel, baseProps()), next = telemetry()
    next.sensors.lidar = { ...next.sensors.lidar, generation: 2, status: 'waiting', values: {} as any }
    await wrapper.setProps({ telemetry: next }); await nextTick()
    const card = wrapper.find('[data-sensor="lidar"]')
    expect(card.text()).not.toContain('126,842')
    expect(card.text()).toContain('等待测量数据')
    expect(card.find('.update-delay').text()).toContain('--')
  })
})
