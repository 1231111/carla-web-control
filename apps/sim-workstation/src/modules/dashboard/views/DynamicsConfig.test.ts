import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import DynamicsConfig from './DynamicsConfig.vue'

function show(props: Record<string, unknown> = {}) {
  return mount(DynamicsConfig, {
    props: { resources: [], selectedId: '', native: true, egoTypeId: 'vehicle.tesla.model3', sceneMassKg: 1847, ...props },
  })
}
const control = (w: ReturnType<typeof show>, name: string) => w.get('[aria-label="' + name + '"]')
const button = (w: ReturnType<typeof show>, title: string) => w.findAll('button').find(row => row.text() === title)!

describe('动力学配置弹层', () => {
  it('分组页签齐全，未接入参数如实标注来源与生效方式', async () => {
    const wrapper = show()
    for (const name of ['车身/载荷', '轮胎', '制动/转向', '动力', '悬架/气动', '道路/环境']) {
      expect(button(wrapper, name)).toBeTruthy()
    }
    expect(wrapper.text()).toContain('换资产生效 · 未接入')
    await button(wrapper, '轮胎').trigger('click')
    expect(wrapper.text()).toContain('前轮胎侧偏刚度')
    expect(wrapper.text()).toContain('只读核验 · 未接入')
    await button(wrapper, '道路/环境').trigger('click')
    expect(wrapper.text()).toContain('路面摩擦 μ')
    expect(wrapper.text()).toContain('逐轮回读未接入')
  })

  it('质量滑杆与数值同步，取消回滚，应用发出档案载荷', async () => {
    const wrapper = show()
    expect((control(wrapper, '试验质量').element as HTMLInputElement).value).toBe('1847')
    await control(wrapper, '试验质量滑杆').setValue('2100')
    expect((control(wrapper, '试验质量').element as HTMLInputElement).value).toBe('2100')
    await button(wrapper, '取消修改').trigger('click')
    expect((control(wrapper, '试验质量').element as HTMLInputElement).value).toBe('1847')
    await control(wrapper, '试验质量').setValue('2100')
    await control(wrapper, '来源说明').setValue('合成试验工况')
    await button(wrapper, '应用并新建档案').trigger('click')
    expect(wrapper.emitted('apply')).toEqual([[{ profileId: '', model: 'tesla-model3', massKg: 2100, source: '用户填写 · 合成试验工况' }]])
  })

  it('3D 预览随参数选中联动高亮，轮胎摩擦滑杆只改预览', async () => {
    const wrapper = show()
    const preview = () => wrapper.get('[data-testid="vehicle-preview-3d"]')
    expect(preview().attributes('data-highlight')).toBe('mass')
    await button(wrapper, '轮胎').trigger('click')
    expect(preview().attributes('data-highlight')).toBe('tire')
    await control(wrapper, '轮胎摩擦系数预览滑杆').setValue('1.3')
    expect(wrapper.text()).toContain('1.30')
    expect(wrapper.text()).toContain('只改预览，不保存、不写入引擎')
    await button(wrapper, '制动/转向').trigger('click')
    expect(preview().attributes('data-highlight')).toBe('brake')
    await control(wrapper, '最大转向角预览滑杆').setValue('25')
    expect(preview().attributes('data-highlight')).toBe('steer')
  })

  it('模型蓝图与原生场景自车不一致时禁止应用', async () => {
    const wrapper = show()
    await control(wrapper, '动力学车辆模型').setValue('nissan-patrol')
    await control(wrapper, '来源说明').setValue('合成试验工况')
    expect(wrapper.text()).toContain('不一致，禁止应用')
    expect(button(wrapper, '应用并新建档案').attributes('disabled')).toBeDefined()
  })
})
