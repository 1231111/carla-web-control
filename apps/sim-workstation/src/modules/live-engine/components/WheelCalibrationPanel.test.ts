import { mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WheelCalibrationPanel from './WheelCalibrationPanel.vue'

function setup(pads: Array<Gamepad | null>) {
  vi.stubGlobal('navigator', { getGamepads: () => pads })
  return mount(WheelCalibrationPanel, {
    global: { stubs: { AwButton: { template: '<button type="button"><slot /></button>' } } },
  })
}

const wheel = (axes: number[]): Gamepad => ({
  id: 'Sports wheel test fixture', index: 0, connected: true, axes,
} as unknown as Gamepad)
const press = (wrapper: VueWrapper, text: string) =>
  wrapper.findAll('button').find(button => button.text().includes(text))!.trigger('click')
const choose = async (wrapper: VueWrapper, selector: string, option: number) => {
  await wrapper.vm.$nextTick()
  const field = wrapper.get<HTMLSelectElement>(selector)
  await field.setValue(field.element.options[option].value)
}

afterEach(() => vi.unstubAllGlobals())

describe('实体方向盘校准', () => {
  it('requires measured endpoints and explicit lock-to-lock angle before applying', async () => {
    const raw = [0, 1, -1]
    const wrapper = setup([wheel(raw)])
    await choose(wrapper, '#wheel-device', 1)
    expect(wrapper.get<HTMLInputElement>('#wheel-travel').element.value).toBe('')
    await choose(wrapper, '#wheel-steering', 1)
    await choose(wrapper, '#wheel-throttle', 2)
    await choose(wrapper, '#wheel-brake', 3)
    raw[0] = -.8; await press(wrapper, '采左止点')
    raw[0] = .1; await press(wrapper, '采中位')
    raw[0] = .9; await press(wrapper, '采右止点')
    await press(wrapper, '采松开')
    raw[1] = -1; await press(wrapper, '采踩尽')
    const pedals = wrapper.findAll('button').filter(button => button.text().includes('采松开') || button.text().includes('采踩尽'))
    await pedals[2].trigger('click')
    raw[2] = 1; await pedals[3].trigger('click')
    expect(wrapper.findAll('button').find(button => button.text() === '应用校准')!.attributes('disabled')).toBeDefined()
    await wrapper.get('#wheel-travel').setValue('900')
    await press(wrapper, '应用校准')
    expect(wrapper.emitted('calibrated')).toEqual([[{
      device: { index: 0, id: 'Sports wheel test fixture' },
      calibration: {
        travelDegrees: 900, steering: { axis: 0, left: -.8, center: .1, right: .9 },
        throttle: { axis: 1, released: 1, pressed: -1 }, brake: { axis: 2, released: -1, pressed: 1 },
      },
    }]])
    wrapper.unmount()
  })

  it('clears the selected device and drafts when the device disconnects or is replaced', async () => {
    const pads = [wheel([0, 0, 0])]
    const wrapper = setup(pads)
    await choose(wrapper, '#wheel-device', 1)
    expect(wrapper.find('#wheel-travel').exists()).toBe(true)
    pads[0] = { ...pads[0], id: 'A different device' }
    await press(wrapper, '刷新')
    expect(wrapper.find('#wheel-travel').exists()).toBe(false)
    expect(wrapper.get('[role="alert"]').text()).toContain('方向盘已断开')
    expect(wrapper.emitted('calibrated')).toBeUndefined()
    wrapper.unmount()
  })
})
