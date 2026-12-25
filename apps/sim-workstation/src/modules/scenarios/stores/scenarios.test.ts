/**
 * src/modules/scenarios/stores/scenarios.test.ts — P16 管理业务：场景库 store 测试。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import { useScenariosStore, scenarioStatusLabel } from './scenarios'
import { fakeScenario, fakeScenarioDetail } from '../../../test-helpers'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: {
    listScenarios: vi.fn(),
    updateScenario: vi.fn(),
  },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

describe('scenarioStatusLabel', () => {
  it('draft/active/archived 文案', () => {
    expect(scenarioStatusLabel('draft')).toBe('草稿')
    expect(scenarioStatusLabel('active')).toBe('已发布')
    expect(scenarioStatusLabel('archived')).toBe('已归档')
  })
})

describe('useScenariosStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('load：种子场景仍列出（含 P16 字段）；按项目/状态走后端查询参数', async () => {
    const seed = fakeScenario({ projectId: null, code: 'urban-intersection', status: 'active', resourceIds: [] })
    vi.mocked(api.listScenarios).mockResolvedValueOnce({ scenarios: [seed] })
    const store = useScenariosStore()
    await store.load({ projectId: 'proj-1', status: 'active' })
    expect(api.listScenarios).toHaveBeenCalledWith({ projectId: 'proj-1', status: 'active' })
    expect(store.items).toHaveLength(1)
    expect(store.items[0].code).toBe('urban-intersection')
  })

  it('load：__unassigned 哨兵拉全量后前端过滤未分配场景', async () => {
    vi.mocked(api.listScenarios).mockResolvedValueOnce({
      scenarios: [
        fakeScenario({ id: 'sc-1', projectId: 'proj-1' }),
        fakeScenario({ id: 'sc-2', projectId: null }),
      ],
    })
    const store = useScenariosStore()
    await store.load({ projectId: '__unassigned' })
    expect(api.listScenarios).toHaveBeenCalledWith({})
    expect(store.items.map((s) => s.id)).toEqual(['sc-2'])
  })

  it('filtered：按名称/编码/分类/标签/地图前端搜索', async () => {
    vi.mocked(api.listScenarios).mockResolvedValueOnce({
      scenarios: [
        fakeScenario({ id: 'sc-1', name: 'Urban Intersection', code: 'urban' }),
        fakeScenario({ id: 'sc-2', name: 'Highway', code: 'hwy', category: 'highway' }),
      ],
    })
    const store = useScenariosStore()
    await store.load()
    store.search = 'hwy'
    expect(store.filtered.map((s) => s.id)).toEqual(['sc-2'])
    store.search = 'urban'
    expect(store.filtered.map((s) => s.id)).toEqual(['sc-1'])
    store.search = 'town03'
    expect(store.filtered.map((s) => s.id)).toEqual(['sc-1', 'sc-2'])
    store.search = 'workstation'
    expect(store.filtered.map((s) => s.id)).toEqual(['sc-1', 'sc-2'])
  })

  it('updateAssignment：归属/状态/资源只传改动字段；失败透传后端字段级原因', async () => {
    vi.mocked(api.listScenarios).mockResolvedValueOnce({ scenarios: [fakeScenario()] })
    const store = useScenariosStore()
    await store.load()
    vi.mocked(api.updateScenario).mockResolvedValueOnce(
      fakeScenarioDetail({ projectId: 'proj-1', status: 'archived' }),
    )
    const updated = await store.updateAssignment('sc-1', { projectId: 'proj-1', status: 'archived' })
    expect(updated.projectId).toBe('proj-1')
    expect(store.items[0].status).toBe('archived')
    vi.mocked(api.updateScenario).mockRejectedValueOnce(
      new Error("code: code 'urban' already exists in this project"),
    )
    await expect(store.updateAssignment('sc-1', { code: 'urban' })).rejects.toThrow('already exists in this project')
  })

  it('load 失败保留旧列表', async () => {
    const store = useScenariosStore()
    vi.mocked(api.listScenarios).mockResolvedValueOnce({ scenarios: [fakeScenario()] })
    await store.load()
    vi.mocked(api.listScenarios).mockRejectedValueOnce(new Error('后端不可达'))
    await expect(store.load()).rejects.toThrow('后端不可达')
    expect(store.items).toHaveLength(1)
  })
})
