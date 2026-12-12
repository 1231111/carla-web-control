import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import LiveDrivingViewport from './LiveDrivingViewport.vue'
import LiveSensorPanel from './LiveSensorPanel.vue'
import { fetchDetectionImage, fetchRawCameraFrame } from '../models/presentation/cameraMedia'

vi.mock('../models/presentation/cameraMedia', () => ({ fetchDetectionImage: vi.fn(), fetchRawCameraFrame: vi.fn(), CAMERA_DOWNLOAD_TIMEOUT_MS: 8000 }))
const media = vi.mocked(fetchDetectionImage)
const raw = vi.mocked(fetchRawCameraFrame)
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
    ego: { id: 34, speed_kmh: 0, rotation: { yaw: 0 }, control: { steer: .5 }, control_source: 'carla_vehicle_control',
      longitudinal_acceleration_mps2: .0001, acceleration_source: 'carla_actor_snapshot' } },
  telemetry: telemetry(), sensorFeed: { session: { world_id: 101, ego_id: 34, camera_id: 42, active: true },
    detection: detection(), detectionReceivedAtMs: 0 } } }
function pedalStatus(throttle: unknown, brake: unknown, source = 'carla_vehicle_control') {
  const { status } = baseProps()
  return { ...status, ego: { ...status.ego, control_source: source, control: { steer: .5, throttle, brake } } }
}
let wrappers: ReturnType<typeof mount>[] = []
beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, get: () => 800 })
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, get: () => 450 })
  URL.revokeObjectURL = vi.fn()
  raw.mockReset().mockResolvedValue(null)
  const saved = new Map<string,string>()
  vi.stubGlobal('localStorage', { getItem: (key: string) => saved.get(key) ?? null,
    setItem: (key: string, value: string) => saved.set(key, value) })
  media.mockImplementation(async result => ({ url: `blob:frame-${result.frame}`, result, receivedAt: performance.now() }))
})
afterEach(() => { wrappers.forEach(wrapper => wrapper.unmount()); wrappers = []; vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); media.mockReset() })
function tracked(component: any, props: any) { const wrapper = mount(component, { props }); wrappers.push(wrapper); return wrapper }

describe('native Vue driving presentation with offline engine packets', () => {
  const spectator = { world_id: '101', ego_id: null, camera_id: 26, camera_parent_id: 25,
    camera_mode: 'spectator', camera_generation: 1, active: false }
  const registered = () => {
    const props = baseProps()
    return { ...props, sensorFeed: { ...props.sensorFeed, session: { ...props.sensorFeed.session,
      camera_parent_id: 34, camera_generation: 1, camera_mode: 'ego' } } }
  }
  it('keeps detection as the default, switches the same viewport to raw frames without boxes and remembers the selection', async () => {
    const props = registered()
    const wrapper = tracked(LiveDrivingViewport, props)
    await flushPromises()
    expect(wrapper.attributes('data-frame')).toBe('10')
    expect(wrapper.findAll('.detection-box')).toHaveLength(1)
    expect(raw).not.toHaveBeenCalled()
    raw.mockResolvedValue({ url: 'blob:raw-11', frame: 11 })
    const [live, detected] = wrapper.findAll('.camera-modes button')
    await live!.trigger('click'); await flushPromises()
    expect(wrapper.attributes('data-frame')).toBe('11')
    expect(wrapper.findAll('.detection-box')).toHaveLength(0)
    const feed = { ...props.sensorFeed, detection: detection({ image_frame: 12, preview_frame: 12 }) }
    await wrapper.setProps({ sensorFeed: feed }); await flushPromises()
    expect(media).toHaveBeenCalledTimes(1)
    const reopened = tracked(LiveDrivingViewport, { ...props, sensorFeed: feed })
    await flushPromises()
    expect(reopened.attributes('data-frame')).toBe('11')
    expect(media).toHaveBeenCalledTimes(1)
    await detected!.trigger('click'); await flushPromises()
    expect(wrapper.attributes('data-frame')).toBe('12')
    expect(wrapper.findAll('.detection-box')).toHaveLength(1)
  })
  it('advances unboxed video at the source cadence, backs off on missing frames and retains the last frame on disconnect', async () => {
    localStorage.setItem('aw-hil.driving-camera-mode', 'live')
    const props = registered()
    props.telemetry.sensors.camera.config.configured_hz = 20
    raw.mockResolvedValueOnce({ url: 'blob:raw-20', frame: 20 }).mockResolvedValueOnce({ url: 'blob:raw-21', frame: 21 })
    const wrapper = tracked(LiveDrivingViewport, props)
    await flushPromises()
    await vi.advanceTimersByTimeAsync(49)
    expect(raw).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1); await nextTick()
    expect(wrapper.attributes('data-frame')).toBe('21')
    expect(raw.mock.calls[1]?.[2]).toBe(20)
    await vi.advanceTimersByTimeAsync(1600); await nextTick()
    expect(raw.mock.calls.length).toBeLessThan(11)
    expect(wrapper.attributes('data-frame')).toBe('21')
    expect(wrapper.attributes('data-fresh')).toBe('false')
    expect(wrapper.findAll('.detection-box')).toHaveLength(0)
    await wrapper.setProps({ connected: false })
    const count = raw.mock.calls.length
    await vi.advanceTimersByTimeAsync(1500)
    expect(raw).toHaveBeenCalledTimes(count)
    expect(wrapper.text()).toContain('连接中断')
  })
  it('aborts pending detection and raw reads on mode changes and rejects their late results', async () => {
    let resolvePair!: (value: any) => void, resolveRaw!: (value: any) => void
    media.mockImplementationOnce(() => new Promise(resolve => { resolvePair = resolve }))
    raw.mockImplementationOnce(() => new Promise(resolve => { resolveRaw = resolve }))
    const wrapper = tracked(LiveDrivingViewport, registered())
    await flushPromises()
    expect(raw).not.toHaveBeenCalled()
    const [live, detected] = wrapper.findAll('.camera-modes button')
    await live!.trigger('click'); await flushPromises()
    const [result, pairSignal] = media.mock.calls[0]!
    expect(pairSignal.aborted).toBe(true)
    resolvePair({ url: 'blob:late-pair', result, receivedAt: 0 })
    await flushPromises()
    expect(wrapper.find('.camera-image').exists()).toBe(false)
    await detected!.trigger('click'); await flushPromises()
    expect(raw.mock.calls[0]![1].aborted).toBe(true)
    resolveRaw({ url: 'blob:late-raw', frame: 99 }); await flushPromises()
    expect(wrapper.attributes('data-frame')).toBe('10')
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:late-raw')
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:late-pair')
  })
  it('renders a verified spectator camera and keeps driving measurements hidden without an ego', async () => {
    const wrapper = tracked(LiveDrivingViewport, { ...baseProps(), sensorFeed: { session: spectator,
      detection: detection({ camera_id: 26, parent_id: 25 }), detectionReceivedAtMs: 0 } })
    await flushPromises()
    expect(wrapper.find('.camera-image').attributes('src')).toBe('blob:frame-10')
    expect(wrapper.find('.spectator-label').text()).toBe('旁观相机')
    expect(wrapper.find('.driving-hud').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('等待仿真引擎连接')
  })
  it('ignores foreign boxes, shows a verified raw frame, and releases it on source change', async () => {
    raw.mockResolvedValueOnce({ url: 'blob:raw', frame: 75 })
    const wrapper = tracked(LiveDrivingViewport, { ...baseProps(), sensorFeed: { session: spectator,
      detection: detection({ camera_id: 26, parent_id: 77 }), detectionReceivedAtMs: 0 } })
    await flushPromises()
    expect(raw.mock.calls[0]![0]).toBe('world_id=101&camera_id=26&parent_id=25&generation=1')
    expect(wrapper.attributes('data-frame')).toBe('75')
    expect(wrapper.find('.camera-image').attributes('src')).toBe('blob:raw')
    expect(wrapper.findAll('.detection-box')).toHaveLength(0)
    expect(media).not.toHaveBeenCalled()
    await wrapper.setProps({ sensorFeed: { session: { ...spectator, camera_id: null, camera_mode: null }, detection: null } })
    await flushPromises()
    expect(wrapper.find('.camera-image').exists()).toBe(false)
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:raw')
    expect(wrapper.text()).toContain('当前地图尚无自车')
    expect(wrapper.text()).toContain('车辆运行控制')
  })
  it('retains the last pair on a short detection gap, but clears it on a new camera generation', async () => {
    const wrapper = tracked(LiveDrivingViewport, { ...baseProps(), sensorFeed: { session: spectator,
      detection: detection({ camera_id: 26, parent_id: 25 }), detectionReceivedAtMs: 0 } })
    await flushPromises()
    await wrapper.setProps({ sensorFeed: { session: spectator, detection: null } })
    expect(wrapper.find('.camera-image').attributes('src')).toBe('blob:frame-10')
    await wrapper.setProps({ sensorFeed: { session: { ...spectator, camera_generation: 2 },
      detection: detection({ camera_id: 26, parent_id: 25 }), detectionReceivedAtMs: 0 } })
    await flushPromises()
    expect(wrapper.find('.camera-image').exists()).toBe(false)
    expect(media).toHaveBeenCalledTimes(1)
  })
  it('displays a real same-frame pair, ordinary actors only, zero speed/acceleration and actual right steer', async () => {
    const props = baseProps()
    props.telemetry.sensors.imu.values.accelerometer_mps2.x = .087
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
  it('labels the keyboard angle separately and keeps multi-turn wheel calibration', async () => {
    const wrapper = tracked(LiveDrivingViewport, baseProps())
    const steering = wrapper.get('.steering-instrument')
    await wrapper.setProps({ manualSteering: { input: 'keyboard', angle: 180 } })
    expect(steering.attributes('data-steering-source')).toBe('keyboard')
    expect(steering.get('.steering-rotation').attributes('data-steering-angle')).toBe('180')
    expect(steering.text()).toContain('+180°')
    await wrapper.setProps({ manualSteering: { input: 'wheel', angle: -270 } })
    expect(steering.attributes('data-steering-source')).toBe('calibrated_gamepad')
    expect(steering.get('.steering-rotation').attributes('data-steering-angle')).toBe('-270')
    await wrapper.setProps({ manualSteering: null })
    expect(steering.attributes('data-steering-source')).toBe('carla_vehicle_control')
  })
  it('shows only vehicle pedal observations, including zero, without waiting for the 500 ms motion sample', async () => {
    const wrapper = tracked(LiveDrivingViewport, { ...baseProps(), manualSteering: { input: 'keyboard', angle: 180 } })
    const values = () => wrapper.findAll('.pedal-value').map(item => item.text())
    expect(values()).toEqual(['--', '--'])
    await wrapper.setProps({ status: pedalStatus(.25, 0, 'local') })
    expect(values()).toEqual(['--', '--'])
    expect(wrapper.find('[role="meter"]').exists()).toBe(false)
    await wrapper.setProps({ status: pedalStatus(0, 1) })
    expect(values()).toEqual(['0%', '100%'])
    expect(wrapper.get('[data-driving-metric="brake"] [role="meter"]').attributes('aria-valuenow')).toBe('100')
    await vi.advanceTimersByTimeAsync(100)
    await wrapper.setProps({ status: pedalStatus(.25, 0) })
    expect(values()).toEqual(['25%', '0%'])
    expect(wrapper.get('[data-driving-metric="throttle"] .pedal-fill').attributes('style')).toContain('width: 25%')
    await wrapper.setProps({ manualSteering: { input: 'wheel', angle: -270 }, status: pedalStatus(0, .375) })
    expect(values()).toEqual(['0%', '38%'])
    expect(wrapper.get('[data-driving-metric="brake"] .pedal-fill').attributes('style')).toContain('width: 37.5%')
  })
  it('rejects invalid pedal values independently and marks only the affected last observation', async () => {
    const wrapper = tracked(LiveDrivingViewport, baseProps())
    for (const invalid of [-.1, 1.1, NaN, Infinity, '0', true, null, undefined]) {
      await wrapper.setProps({ status: pedalStatus(invalid, invalid) })
      expect(wrapper.findAll('.pedal-value').map(item => item.text())).toEqual(['--', '--'])
    }
    await wrapper.setProps({ status: pedalStatus(.25, 0) })
    await wrapper.setProps({ status: pedalStatus(null, .5) })
    expect(wrapper.get('[data-driving-metric="throttle"].retained').text()).toBe('油门25%')
    expect(wrapper.get('.pedal-status').text()).toContain('油门延迟')
    expect(wrapper.get('[data-driving-metric="brake"]').text()).toBe('刹车50%')
  })
  it('retains pedals through stale and offline snapshots, and accepts fresh zero on reconnect', async () => {
    const wrapper = tracked(LiveDrivingViewport, { ...baseProps(), status: pedalStatus(.25, 0) })
    await vi.advanceTimersByTimeAsync(3000)
    const pedals = wrapper.get('.pedal-metrics')
    expect(wrapper.get('.pedal-status').text()).toBe('踏板延迟 · 保留末次值')
    expect(pedals.text()).toBe('油门25%刹车0%')
    await wrapper.setProps({ connected: false, status: pedalStatus(0, 1), statusReceivedAtMs: 3000 })
    expect(wrapper.get('.pedal-status').text()).toBe('踏板离线 · 保留末次值')
    expect(pedals.text()).toBe('油门25%刹车0%')
    await wrapper.setProps({ connected: true })
    expect(wrapper.find('.pedal-status').exists()).toBe(false)
    expect(pedals.text()).toBe('油门0%刹车100%')
  })
  it.each([{ world_id: 102 }, { ego_id: 35 }])('drops old pedal observations when the session changes to %o before the status', async change => {
    const props = baseProps()
    const wrapper = tracked(LiveDrivingViewport, { ...props, status: pedalStatus(.25, 0) })
    await wrapper.setProps({ sensorFeed: { ...props.sensorFeed, session: { ...props.sensorFeed.session, ...change } } })
    expect(wrapper.findAll('.pedal-value').map(item => item.text())).toEqual(['--', '--'])
    expect(wrapper.find('.pedal-fill').exists()).toBe(false)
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
  it('shows measured camera dimensions, configured capture target and measured capture/inference separately', async () => {
    const props = baseProps()
    props.telemetry.sensors.camera.config.configured_hz = 15
    const wrapper = tracked(LiveSensorPanel, { ...props,
      status: { ...props.status, stream: { preset: '720p30', width: 1280, height: 720, fps: 30 } } })
    const card = () => wrapper.get('[data-sensor="camera"]')
    expect(card().get('.sensor-readings').text()).toContain('图像尺寸2,560 × 1,440')
    expect(card().get('.sensor-readings').text()).toContain('采集目标15 FPS')
    expect(card().get('.sensor-readings').text()).toContain('实测采集10.0 FPS')
    expect(card().get('.sensor-readings').text()).toContain('实测推理4.0 FPS')

    const next = telemetry()
    next.sensors.camera = rawSensor('camera', 43, { width: 1280, height: 720 },
      { generation: 2, measured_hz: 14.6, config: { configured_hz: 30 } })
    await wrapper.setProps({ telemetry: next })
    expect(card().text()).not.toMatch(/15 FPS|2,560 × 1,440/)
    await vi.advanceTimersByTimeAsync(1000)
    expect(card().get('.sensor-readings').text()).toContain('图像尺寸1,280 × 720')
    expect(card().get('.sensor-readings').text()).toContain('采集目标30 FPS')
    expect(card().get('.sensor-readings').text()).toContain('实测采集14.6 FPS')
    expect(card().get('.sensor-readings').text()).toContain('实测推理—')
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
