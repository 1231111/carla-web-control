/**
 * src/modules/projects/stores/projects.test.ts — P16 管理业务：项目 store 测试。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import { useProjectsStore, projectStatusLabel } from './projects'
import { fakeProject, fakeProjectDetail } from '../../../test-helpers'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: {
    listProjects: vi.fn(),
    getProject: vi.fn(),
    createProject: vi.fn(),
    updateProject: vi.fn(),
    archiveProject: vi.fn(),
    deleteProject: vi.fn(),
  },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

describe('projectStatusLabel', () => {
  it('active→进行中，archived→已归档', () => {
    expect(projectStatusLabel('active')).toBe('进行中')
    expect(projectStatusLabel('archived')).toBe('已归档')
  })
})

describe('useProjectsStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('load：加载列表并选中；失败保留旧列表并记 error', async () => {
    vi.mocked(api.listProjects).mockResolvedValueOnce({ projects: [fakeProject()] })
    const store = useProjectsStore()
    await store.load()
    expect(store.items).toHaveLength(1)
    expect(store.items[0].code).toBe('demo-project')
    vi.mocked(api.listProjects).mockRejectedValueOnce(new Error("code: code 'x' already exists"))
    await expect(store.load()).rejects.toThrow("code: code 'x' already exists")
    // 旧列表保留。
    expect(store.items).toHaveLength(1)
    expect(store.error).toContain('already exists')
  })

  it('create/update/archive/remove：成功后本地列表同步更新', async () => {
    const store = useProjectsStore()
    vi.mocked(api.createProject).mockResolvedValueOnce(fakeProject())
    await store.create({ name: '演示项目' })
    expect(store.items).toHaveLength(1)
    vi.mocked(api.updateProject).mockResolvedValueOnce(fakeProject({ name: '改名后' }))
    await store.update('proj-1', { name: '改名后' })
    expect(store.items[0].name).toBe('改名后')
    vi.mocked(api.archiveProject).mockResolvedValueOnce(fakeProject({ status: 'archived' }))
    await store.archive('proj-1')
    expect(store.items[0].status).toBe('archived')
    vi.mocked(api.deleteProject).mockResolvedValueOnce({ deleted: 'proj-1' })
    await store.remove('proj-1')
    expect(store.items).toHaveLength(0)
  })

  it('loadDetail：返回关联计数并记下 selected', async () => {
    const store = useProjectsStore()
    vi.mocked(api.getProject).mockResolvedValueOnce(fakeProjectDetail({ scenarioCount: 2, testPlanCount: 1, testTaskCount: 3 }))
    const detail = await store.loadDetail('proj-1')
    expect(detail.scenarioCount).toBe(2)
    expect(detail.testTaskCount).toBe(3)
    expect(store.selectedId).toBe('proj-1')
  })

  it('迟到的项目详情不能将任务筛选入口切回旧项目', async () => {
    const store = useProjectsStore()
    let release!: (value: ReturnType<typeof fakeProjectDetail>) => void
    vi.mocked(api.getProject).mockImplementationOnce(() => new Promise(resolve => { release = resolve }))
    const first = store.loadDetail('proj-1')
    vi.mocked(api.getProject).mockResolvedValueOnce(fakeProjectDetail({ id: 'proj-2' }))
    await store.loadDetail('proj-2')
    release(fakeProjectDetail())
    await first
    expect(store.detail?.id).toBe('proj-2')
    expect(store.selectedId).toBe('proj-2')
  })

  it('remove 失败（有关联时后端 400）透传原因、列表不动', async () => {
    const store = useProjectsStore()
    vi.mocked(api.listProjects).mockResolvedValueOnce({ projects: [fakeProject()] })
    await store.load()
    vi.mocked(api.deleteProject).mockRejectedValueOnce(new Error('project has linked items'))
    await expect(store.remove('proj-1')).rejects.toThrow('project has linked items')
    expect(store.items).toHaveLength(1)
  })
})
