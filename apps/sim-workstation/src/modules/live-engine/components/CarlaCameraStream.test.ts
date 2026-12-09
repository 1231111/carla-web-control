import { afterEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { liveEngineApi } from '../services/liveEngine'
import CarlaCameraStream from './CarlaCameraStream.vue'

vi.mock('../services/liveEngine', () => ({ liveEngineApi: { setCameraPreset: vi.fn() } }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const initial = {
  connected: true, connected_at: 100, ego: { id: 27 },
  camera_geometry: { camera_id: 33 },
  stream: { preset: 'balanced', width: 1280, height: 720, fps: 20 },
  sensor_telemetry: { sensors: { camera: { sensor_id: 33, parent_id: 27, status: 'live', measured_hz: 10.16 } } },
}
const panel = () => mount(CarlaCameraStream, { props: { status: initial, locked: false }, global: { stubs: {
  AwPanel: { template: '<section><slot /></section>' },
  AwSelect: {
    props: ['modelValue', 'options', 'disabled'], emits: ['update:modelValue'],
    template: '<select :value="modelValue" :disabled="disabled" @change="$emit(\'update:modelValue\', $event.target.value)"><option v-for="option in options" :value="option.value">{{option.label}}</option></select>',
  },
  AwButton: { props: ['disabled'], template: '<button :disabled="disabled"><slot /></button>' },
} } })

describe('工作站车载相机档位', () => {
  it('选择不发送写入，应用后等待新真实相机和操作结果', async () => {
    const wrapper = panel()
    vi.mocked(liveEngineApi.setCameraPreset).mockResolvedValue('stream30')
    expect(wrapper.get('select').element.value).toBe('balanced')
    expect(wrapper.text()).toContain('1280×720 · 20 FPS')
    expect(wrapper.get('[data-testid="camera-measured-fps"]').text()).toBe('10.2 FPS')
    await wrapper.get('select').setValue('720p30')
    expect(liveEngineApi.setCameraPreset).not.toHaveBeenCalled()
    await wrapper.get('[data-testid="camera-preset-apply"]').trigger('click'); await flushPromises()
    expect(liveEngineApi.setCameraPreset).toHaveBeenCalledWith('720p30', initial, expect.any(AbortSignal))
    expect(wrapper.get('[role="status"]').text()).toContain('等待确认')
    const next = { ...initial, stream: { ...initial.stream, preset: '720p30', fps: 30 },
      operation_queue: { history: [{ id: 'stream30', status: 'succeeded' }] } }
    await wrapper.setProps({ status: next })
    expect(wrapper.get('[role="status"]').text()).toContain('等待确认')
    await wrapper.setProps({ status: { ...next, camera_geometry: { camera_id: 34 } } })
    expect(wrapper.get('[role="status"]').text()).toContain('已确认')
    expect(wrapper.text()).toContain('1280×720 · 30 FPS')
    expect(wrapper.get('[data-testid="camera-measured-fps"]').text()).toBe('—')
  })

  it('保留 Run 和安全停车锁保护，队列失败显示真实原因', async () => {
    const wrapper = panel()
    await wrapper.get('select').setValue('720p30')
    await wrapper.setProps({ locked: true })
    expect(wrapper.get('[data-testid="camera-preset-apply"]').attributes('disabled')).toBeDefined()
    await wrapper.setProps({ locked: false, status: { ...initial, safety: { emergency_stop: true } } })
    expect(wrapper.get('[data-testid="camera-preset-apply"]').attributes('disabled')).toBeDefined()
    expect(liveEngineApi.setCameraPreset).not.toHaveBeenCalled()
    await wrapper.setProps({ status: initial })
    vi.mocked(liveEngineApi.setCameraPreset).mockResolvedValue('stream30')
    await wrapper.get('[data-testid="camera-preset-apply"]').trigger('click'); await flushPromises()
    await wrapper.setProps({ status: { ...initial, operation: { id: 'stream30', status: 'failed', result: { error: '实际挂载失败' } } } })
    expect(wrapper.get('[role="alert"]').text()).toBe('实际挂载失败')
  })
})
