import { expect, it } from 'vitest'
import { h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import type { ManagedResource } from '../contracts/index'
import { AwSelect, AwTable } from '../../../shared/components'
import { fakeManagedResource } from '../../../test-helpers'
import VehiclePhysicsDetail from './VehiclePhysicsDetail.vue'

const native = {
  schemaVersion: 'aw-hil.vehicle-physics/1', sha256: 'a'.repeat(64),
  source: { kind: 'carla-native', engineVersion: '1.0', blueprintId: 'vehicle.test.fixture',
    gatewayId: 'e92927b1-c2b6-49f1-bdb9-10560c476e19', worldId: '18446744073709551615',
    actorId: 99, frameStart: 15, frameEnd: 16, observedAt: '2026-01-01T00:00:00Z' },
  massKg: 1590, wheelbaseM: 2.81, centerOfMassSettingM: { x: 0, y: 0, z: -0.1 },
  wheels: ['RR', 'RL', 'FL', 'FR'].map((position, i) => ({
    position, maxSteerAngleDeg: i < 2 ? 0 : 42, steeringEnabled: i >= 2,
    frictionMultiplier: i === 0 ? null : i,
  })),
}
const reference = {
  ...native, sha256: 'b'.repeat(64), centerOfMassSettingM: null, centerOfMassM: { x: 1.5, y: 0, z: 0.46 },
  wheels: native.wheels.map(wheel => ({ ...wheel, frictionMultiplier: null })),
  source: { kind: 'reference', documentId: 'test-report', documentSha256: 'c'.repeat(64),
    blueprintId: 'vehicle.test.fixture', tirePressureKPa: 230, tireTemperatureC: 0, escEnabled: false },
}
const config = { model: 'carla-vehicle', physicsProfile: native }
const car = fakeManagedResource({ id: 'vehicle-a', version: 2, config,
  history: [{ version: 1, config: { ...config, physicsProfile: { ...native, massKg: 1500, sha256: 'd'.repeat(64) } } }] })

function setup(resource: ManagedResource = car) {
  return mount(VehiclePhysicsDetail, { props: { resource }, global: { plugins: [ElementPlus] },
    slots: { default: () => h('pre', { class: 'original-json' }, JSON.stringify(resource.config, null, 2)) } })
}

it('四轮按轮位映射，零和关闭不作缺测；历史选择不改写当前资源', async () => {
  const original = structuredClone(car)
  const wrapper = setup()
  const section = wrapper.get('[data-testid="vehicle-physics"]')
  expect(section.text()).toContain('未应用到车辆，未完成实车标定')
  expect(section.text()).toContain('轴距（轮心几何估算）2.81 m')
  expect(section.text()).toContain('Z -0.1 m')
  expect(section.text()).toContain('15 – 16')
  expect(section.text()).toContain('世界 ID18446744073709551615')
  expect(section.get('.hash').text()).toContain(native.sha256)
  const rows = section.findComponent(AwTable).props('data')
  expect(rows).toContainEqual({ label: '轮胎摩擦倍率', FL: '2', FR: '3', RL: '1', RR: '缺测' })
  expect(rows).toContainEqual({ label: '最大转角 (°)', FL: '42', FR: '42', RL: '0', RR: '0' })
  expect(rows).toContainEqual({ label: '转向', FL: '启用', FR: '启用', RL: '关闭', RR: '关闭' })
  section.findComponent(AwSelect).vm.$emit('update:modelValue', 1)
  await flushPromises()
  expect(section.text()).toContain('历史版本仅供核对')
  expect(section.text()).toContain('1500 kg')
  expect(section.text()).not.toContain(native.sha256)
  expect(section.get('pre').text()).toContain('"massKg": 1500')
  expect(car).toEqual(original)
  wrapper.unmount()
})

it('参考来源保留后轴原点、胎温零、ESC关闭和文件摘要，不适用区别于原生缺测', () => {
  const wrapper = setup({ ...car, id: 'vehicle-reference', config: { ...config, physicsProfile: reference }, history: [] })
  const section = wrapper.get('[data-testid="vehicle-physics"]')
  expect(section.text()).toContain('来源待核验')
  expect(section.text()).toContain('参考重心（后轴中心地面投影为原点）')
  expect(section.text()).toContain('胎压230 kPa')
  expect(section.text()).toContain('胎温0 °C')
  expect(section.text()).toContain('车身稳定控制（ESC）关闭')
  expect(section.get('.hash').text()).toContain(reference.source.documentSha256)
  expect(section.findComponent(AwTable).props('data')).toContainEqual(
    { label: '轮胎摩擦倍率', FL: '不适用', FR: '不适用', RL: '不适用', RR: '不适用' })
  wrapper.unmount()
})

it('旧资源原JSON保留；有历史但当前缺失和未知格式均不冒充有效档案', async () => {
  const legacy = fakeManagedResource()
  const old = setup(legacy)
  expect(old.get('.original-json').text()).toContain('sedan')
  expect(old.find('[data-testid="vehicle-physics"]').exists()).toBe(false)
  old.unmount()
  const wrapper = setup({ ...car, config: legacy.config })
  expect(wrapper.get('[data-testid="vehicle-physics"]').text()).toContain('本版本未登记物理参数')
  expect(wrapper.findComponent(AwTable).exists()).toBe(false)
  await wrapper.setProps({ resource: { ...car, config: { physicsProfile: { ...native, schemaVersion: 'unknown' } } } })
  expect(wrapper.get('[data-testid="vehicle-physics"]').text()).toContain('无法识别物理参数格式或来源')
  expect(wrapper.findComponent(AwTable).exists()).toBe(false)
  expect(wrapper.get('pre').text()).toContain('"schemaVersion": "unknown"')
  wrapper.unmount()
})
