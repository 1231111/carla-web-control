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
  it('单页纵向排列：常用置顶、高级折叠，无二级页签，只读/未接入如实标注', async () => {
    const wrapper = show()
    // 二级页签已去掉：分组只作为折叠标题出现，不是切换按钮
    for (const name of ['车身/载荷', '轮胎', '制动/转向', '动力', '悬架/气动', '道路/环境']) {
      expect(wrapper.findAll('button').find(row => row.text() === name)).toBeUndefined()
      expect(wrapper.text()).toContain(name)
    }
    // 常用参数同页直接可见：试验质量、轮胎摩擦、前/后制动扭矩、最大转向角
    for (const label of ['试验质量', '轮胎摩擦系数（四轮同值）', '前轮制动扭矩', '后轮制动扭矩', '最大转向角（前轮）']) {
      expect(wrapper.text()).toContain(label)
    }
    expect(wrapper.text()).toContain('配置值（保存进档案）')
    expect(wrapper.text()).toContain('运行时直接生效 · 保存档案版本后 Run 初始化写入回读')
    expect(wrapper.text()).toContain('换资产生效 · 只读回读')
    expect(wrapper.text()).toContain('前轮胎侧偏刚度')
    expect(wrapper.text()).toContain('只读回读 · 蓝图值不可运行时改')
    expect(wrapper.text()).toContain('模型层未接入')
    expect(wrapper.text()).toContain('动力学档案')
    // 高级分组默认收起，一键展开全部
    const sections = wrapper.findAll('details.group-section')
    expect(sections.length).toBeGreaterThan(0)
    expect(sections.every(section => section.attributes('open') === undefined)).toBe(true)
    await button(wrapper, '一键展开全部高级参数').trigger('click')
    expect(wrapper.findAll('details.group-section')
      .every(section => section.attributes('open') !== undefined)).toBe(true)
  })

  it('质量滑杆与数值同步，取消回滚，应用只保存改过的参数', async () => {
    const wrapper = show()
    expect((control(wrapper, '试验质量').element as HTMLInputElement).value).toBe('1847')
    await control(wrapper, '试验质量滑杆').setValue('2100')
    expect((control(wrapper, '试验质量').element as HTMLInputElement).value).toBe('2100')
    await button(wrapper, '取消修改').trigger('click')
    expect((control(wrapper, '试验质量').element as HTMLInputElement).value).toBe('1847')
    await control(wrapper, '试验质量').setValue('2100')
    await control(wrapper, '来源说明').setValue('合成试验工况')
    await button(wrapper, '应用并新建档案').trigger('click')
    expect(wrapper.emitted('apply')).toEqual([[{
      profileId: '', model: 'tesla-model3', massKg: 2100,
      params: { massKg: 2100 }, source: '用户填写 · 合成试验工况',
    }]])
  })

  it('3D 预览随参数选中联动高亮，配置滑杆同步预览并标记已改', async () => {
    const wrapper = show()
    const preview = () => wrapper.get('[data-testid="vehicle-preview-3d"]')
    expect(preview().attributes('data-highlight')).toBe('mass')
    await control(wrapper, '轮胎摩擦系数（四轮同值）配置滑杆').trigger('focus')
    expect(preview().attributes('data-highlight')).toBe('tire')
    await control(wrapper, '轮胎摩擦系数（四轮同值）配置滑杆').setValue('1.3')
    expect(wrapper.text()).toContain('1.30')
    expect(wrapper.text()).toContain('已改')
    await control(wrapper, '前轮制动扭矩配置滑杆').trigger('focus')
    expect(preview().attributes('data-highlight')).toBe('brake')
    await control(wrapper, '最大转向角（前轮）配置滑杆').setValue('25')
    expect(preview().attributes('data-highlight')).toBe('steer')
  })

  it('当前值优先引擎回读真数，只改摩擦时 params 只含四轮摩擦', async () => {
    const wrapper = show({
      readback: {
        mass_kg: 1900, center_of_mass_m: { x: 0, y: 0, z: 0.1 }, max_torque_nm: 600,
        wheels: [
          { position: 'FL', friction_multiplier: 0.9, max_brake_torque_nm: 4200, max_steer_angle_deg: 38, cornering_stiffness: 90000, spring_rate: 30000 },
          { position: 'RL', friction_multiplier: 0.9, max_brake_torque_nm: 2600, cornering_stiffness: 85000 },
        ],
      },
    })
    expect((control(wrapper, '试验质量').element as HTMLInputElement).value).toBe('1900')
    expect(wrapper.text()).toContain('引擎回读')
    expect(wrapper.text()).toContain('4200')
    expect(wrapper.text()).toContain('90000')
    await control(wrapper, '轮胎摩擦系数（四轮同值）配置滑杆').setValue('1.1')
    await control(wrapper, '来源说明').setValue('合成试验工况')
    await button(wrapper, '应用并新建档案').trigger('click')
    const payload = (wrapper.emitted('apply') as unknown[][])[0][0] as { params: unknown }
    expect(payload.params).toEqual({
      wheels: ['FL', 'FR', 'RL', 'RR'].map(position => ({ position, frictionMultiplier: 1.1 })),
    })
  })

  it('无回读时质心滑杆只预览不发送，ABS 开关进 params', async () => {
    const wrapper = show()
    expect(wrapper.text()).toContain('需引擎回读后可配')
    await control(wrapper, '质心高度（需引擎回读后可配）预览滑杆').setValue('0.65')
    await control(wrapper, 'ABS 防抱死（四轮）').setValue(false)
    await control(wrapper, '来源说明').setValue('合成试验工况')
    await button(wrapper, '应用并新建档案').trigger('click')
    const payload = (wrapper.emitted('apply') as unknown[][])[0][0] as { params: unknown }
    expect(payload.params).toEqual({
      wheels: ['FL', 'FR', 'RL', 'RR'].map(position => ({ position, absEnabled: false })),
    })
  })

  it('有回读时质心高度换算 centerOfMassM.z 绝对值', async () => {
    const wrapper = show({ readback: { center_of_mass_m: { x: 0, y: 0, z: 0.1 }, cg_height_m: 0.55 } })
    await control(wrapper, '质心高度（换算 centerOfMassM.z 绝对值）配置滑杆').setValue('0.65')
    await control(wrapper, '来源说明').setValue('合成试验工况')
    await button(wrapper, '应用并新建档案').trigger('click')
    const payload = (wrapper.emitted('apply') as unknown[][])[0][0] as { params: unknown }
    expect(payload.params).toEqual({ centerOfMassM: { z: 0.2 } })
  })

  it('未调整参数或缺来源说明时禁止应用', async () => {
    const wrapper = show()
    await control(wrapper, '来源说明').setValue('合成试验工况')
    expect(wrapper.text()).toContain('尚未调整任何参数')
    expect(button(wrapper, '应用并新建档案').attributes('disabled')).toBeDefined()
  })

  it('模型蓝图与原生场景自车不一致时禁止应用', async () => {
    const wrapper = show()
    await control(wrapper, '动力学车辆模型').setValue('nissan-patrol')
    await control(wrapper, '试验质量').setValue('2100')
    await control(wrapper, '来源说明').setValue('合成试验工况')
    expect(wrapper.text()).toContain('不一致，禁止应用')
    expect(button(wrapper, '应用并新建档案').attributes('disabled')).toBeDefined()
  })
})
