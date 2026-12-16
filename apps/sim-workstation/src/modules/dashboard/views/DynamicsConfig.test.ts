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
  it('单页纵向排列：常用置顶、高级折叠，无二级页签，未接入参数如实标注', async () => {
    const wrapper = show()
    // 二级页签已去掉：分组只作为折叠标题出现，不是切换按钮
    for (const name of ['车身/载荷', '轮胎', '制动/转向', '动力', '悬架/气动', '道路/环境']) {
      expect(wrapper.findAll('button').find(row => row.text() === name)).toBeUndefined()
      expect(wrapper.text()).toContain(name)
    }
    // 常用参数同页直接可见：试验质量、轮胎摩擦、路面 μ、制动、转向
    for (const label of ['试验质量', '轮胎摩擦系数', '路面摩擦 μ', '最大制动力', '最大转向角']) {
      expect(wrapper.text()).toContain(label)
    }
    expect(wrapper.text()).toContain('换资产生效 · 未接入')
    expect(wrapper.text()).toContain('前轮胎侧偏刚度')
    expect(wrapper.text()).toContain('只读核验 · 未接入')
    expect(wrapper.text()).toContain('逐轮回读未接入')
    // 高级分组默认收起，一键展开全部
    const sections = wrapper.findAll('details.group-section')
    expect(sections.length).toBeGreaterThan(0)
    expect(sections.every(section => section.attributes('open') === undefined)).toBe(true)
    await button(wrapper, '一键展开全部高级参数').trigger('click')
    expect(wrapper.findAll('details.group-section')
      .every(section => section.attributes('open') !== undefined)).toBe(true)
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
    await control(wrapper, '轮胎摩擦系数预览滑杆').trigger('focus')
    expect(preview().attributes('data-highlight')).toBe('tire')
    await control(wrapper, '轮胎摩擦系数预览滑杆').setValue('1.3')
    expect(wrapper.text()).toContain('1.30')
    expect(wrapper.text()).toContain('只改预览，不保存、不写入引擎')
    await control(wrapper, '最大制动力预览滑杆').trigger('focus')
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
