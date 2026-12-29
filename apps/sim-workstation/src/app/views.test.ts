/**
 * src/app/views.test.ts — P02 管理平台框架：页面级测试。
 * 覆盖：管理首页（7 个配置入口 + 工作站入口，无假数字）、404 页。
 * P16：7 个管理模块真实页（列表/空态/详情/门禁/健康文案/监控/身份切换）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import type { Component } from 'vue'
import { nextTick } from 'vue'
import { router } from '../router'
import DashboardView from '../modules/dashboard/views/DashboardView.vue'
import NotFoundView from './views/NotFoundView.vue'
import ProjectsView from '../modules/projects/views/ProjectsView.vue'
import AlgorithmCenterView from '../modules/algorithms/views/AlgorithmCenterView.vue'
import TasksView from '../modules/tasks/views/TasksView.vue'
import ResourcesView from '../modules/resources/views/ResourcesView.vue'
import SystemView from '../modules/system/views/SystemView.vue'
import EvaluationView from '../modules/evaluation/views/EvaluationView.vue'
import DataCenterView from '../modules/data-center/views/DataCenterView.vue'
import { useEvaluationStore } from '../modules/evaluation/stores/evaluation'
import { useDataCenterStore } from '../modules/data-center/stores/dataCenter'
vi.mock('../modules/dashboard/views/BenchViewport.vue', () => ({ default: { template: '<div><slot /></div>' } }))
import { api } from '../api'
import { useTasksStore } from '../modules/tasks/stores/tasks'
import { useSystemStore } from '../modules/system/stores/system'
import { clearPlatformToken, setPlatformToken } from './platformAuth'
import {
  fakeAlgorithm, fakeAppUser, fakeArchivePolicy, fakeArchiveRecord,
  fakeAuditLog, fakeCatalogEntry, fakeCleanupResult, fakeDataCenterOverview,
  fakeEvaluation, fakeEvaluationRule, fakeExportJob, fakeLineage,
  fakeMetricDefinition, fakeMonitoring,
  fakeProject, fakeProjectDetail, fakeTestPlan, fakeTestTask,
} from '../test-helpers'

vi.mock('../modules/live-engine/stores/liveEngine', () => ({ useLiveEngineStore: () => ({ status: null, sensorFeed: null, lastError: '', statusReceivedAtMs: 0, acquire: vi.fn(() => vi.fn()), release: vi.fn(), refresh: vi.fn(async () => {}) }) }))

// 管理页面使用隔离的业务响应。
vi.mock('../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../shared/http/index')>()
  const methods = [
    'getEngineStatus', 'listProjects', 'getProject', 'createProject', 'updateProject', 'archiveProject', 'deleteProject',
    'listScenarios', 'getScenario', 'createScenario', 'updateScenario', 'listScenarioVersions', 'getScenarioVersion',
    'importScenario', 'exportScenario', 'listResources', 'getResource', 'createResource', 'updateResource',
    'deleteResource', 'exportResource', 'importResource', 'getMonitoring', 'listAlgorithms', 'getAlgorithm',
    'createAlgorithm', 'updateAlgorithm', 'healthCheckAlgorithm', 'listTestPlans', 'createTestPlan', 'updateTestPlan',
    'deleteTestPlan', 'listTestTasks', 'getTestTask', 'createTestTask', 'submitTestTask', 'cancelTestTask', 'retryTestTask',
    'listUsers', 'createUser', 'updateUser', 'deleteUser', 'listAuditLogs', 'listMetrics', 'createMetric', 'updateMetric',
    'listEvaluationRules', 'createEvaluationRule', 'listEvaluations', 'evaluateRun', 'getTaskEvaluation',
    'getDataCenterOverview', 'listCatalog', 'getLineage', 'listArchivePolicies', 'createArchivePolicy',
    'deleteArchivePolicy', 'listArchives', 'archiveRun', 'deleteArchive', 'listExports', 'createExport',
    'downloadExport', 'deleteExport', 'cleanupDataCenter',
  ]
  const mocked = { api: Object.fromEntries(methods.map(name => [name, vi.fn()])),
    setApiActor: vi.fn(), getApiActor: vi.fn(() => null) }
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

beforeEach(() => {
  setPlatformToken('T'.repeat(43))
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, data: {
    valid: true, user: { id: 'admin', name: '管理员', role: 'admin' },
    expiresAt: '2027-01-07T00:00:00Z', expiresInSeconds: 15 * 24 * 60 * 60,
  } }), { status: 200, headers: { 'Content-Type': 'application/json' } })))
})

async function settle(): Promise<void> {
  await flushPromises()
  await nextTick()
  await nextTick()
}

function mountWithPlugins(component: Component, options: Parameters<typeof mount>[1] = {}) {
  return mount(component, {
    global: { plugins: [createPinia(), router, ElementPlus] },
    ...options,
  })
}

afterEach(() => {
  clearPlatformToken()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('DashboardView（管理首页）', () => {
  it('独立页面入口齐全，接口无响应时不编造业务数字', async () => {
    await router.push('/')
    await router.isReady()
    const wrapper = mountWithPlugins(DashboardView)
    expect(wrapper.findAll('[data-testid=bench-deck] > button').map(button => button.attributes('aria-label')))
      .toEqual(['配置车辆', '配置场景', '配置算法模型', '配置传感器', '配置环境', '配置动力学', '配置评价目标'])
    expect(wrapper.get('a[href="/scenario-editor?panel=replay"]').text()).toContain('回放分析')
    // 一体化画布：顶部横条（会话带/五步流程）已删除，入口在菜单与槽位行
    expect(wrapper.find('.steps').exists()).toBe(false)
    expect(wrapper.find('.console-bar').exists()).toBe(false)
    await wrapper.get('[data-testid="open-overview"]').trigger('click')
    await settle()
    const overview = document.querySelector('[data-testid="overview-dialog"]')
    expect(overview?.textContent).toContain('读取失败')
    expect(wrapper.find('[data-testid="dashboard-open-workstation"]').exists()).toBe(false) // 入口已去重删除
    // 不得出现任何业务计数类假数据。
    expect(wrapper.text()).not.toMatch(/\d+\s*(个项目|个场景|个任务|次运行)/)
    expect(overview?.textContent).not.toMatch(/\d+\s*(个项目|个场景|个任务|次运行)/)
    wrapper.unmount()
  })
})

describe('NotFoundView（404）', () => {
  it('显示页面不存在，可返回管理首页', async () => {
    await router.push('/no-such-page-xyz')
    await router.isReady()
    const wrapper = mountWithPlugins(NotFoundView)
    expect(wrapper.text()).toContain('页面不存在')
    await wrapper.find('[data-testid="not-found-home"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/')
    wrapper.unmount()
  })
})

function resetBusinessMocks() {
  vi.resetAllMocks()
  setActivePinia(createPinia())
}

describe('项目归档页面', () => {
  beforeEach(resetBusinessMocks)

  it('项目页：空态“暂无项目”；有数据时列出编码/名称/状态', async () => {
    vi.mocked(api.listProjects).mockResolvedValue({ projects: [] })
    const empty = mountWithPlugins(ProjectsView)
    await settle()
    expect(empty.text()).toContain('暂无项目')
    empty.unmount()

    vi.mocked(api.listProjects).mockResolvedValue({ projects: [fakeProject()] })
    const wrapper = mountWithPlugins(ProjectsView)
    await settle()
    expect(wrapper.text()).toContain('demo-project')
    expect(wrapper.text()).toContain('演示项目')
    expect(wrapper.text()).toContain('进行中')
    expect(wrapper.text()).not.toContain('模块未接入')
    wrapper.unmount()
  })

  it('项目页：行点击后详情显示关联计数', async () => {
    vi.mocked(api.listProjects).mockResolvedValue({ projects: [fakeProject()] })
    vi.mocked(api.getProject).mockResolvedValue(fakeProjectDetail())
    const wrapper = mountWithPlugins(ProjectsView)
    await settle()
    await wrapper.find('[data-testid="project-row"]').trigger('click')
    await settle()
    expect(wrapper.text()).toContain('2 个场景')
    expect(wrapper.text()).toContain('3 个测试任务')
    wrapper.unmount()
  })

})

describe('算法与任务真实页', () => {
  beforeEach(resetBusinessMocks)

  it('算法页：健康文案诚实（未验证），不出现“已连接/正常”', async () => {
    vi.mocked(api.listAlgorithms).mockResolvedValue({
      algorithms: [
        fakeAlgorithm({ health: 'unverified' }),
        fakeAlgorithm({ id: 'alg-2', name: '离线算法', protocol: 'none', health: 'not_connected' }),
      ],
    })
    const wrapper = mountWithPlugins(AlgorithmCenterView)
    await settle()
    expect(wrapper.text()).toContain('未验证')
    expect(wrapper.text()).toContain('未接入')
    expect(wrapper.text()).not.toMatch(/已连接|正常/)
    wrapper.unmount()
  })

  it('任务页：空态“暂无测试任务”；任务按钮按派生状态门禁', async () => {
    vi.mocked(api.listProjects).mockResolvedValue({ projects: [fakeProject()] })
    vi.mocked(api.listScenarios).mockResolvedValue({ scenarios: [] })
    vi.mocked(api.listAlgorithms).mockResolvedValue({ algorithms: [] })
    vi.mocked(api.listTestPlans).mockResolvedValue({ testPlans: [fakeTestPlan()] })
    vi.mocked(api.listTestTasks).mockResolvedValue({
      testTasks: [
        fakeTestTask({ id: 'task-draft', status: 'draft', storedStatus: 'draft' }),
        fakeTestTask({ id: 'task-running', name: '运行中任务', status: 'running', storedStatus: 'submitted', runIds: ['run-1'] }),
      ],
    })
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(TasksView, { global: { plugins: [pinia, router, ElementPlus] } })
    await settle()
    expect(wrapper.text()).toContain('演示测试任务')
    expect(wrapper.text()).toContain('运行中任务')

    const store = useTasksStore()
    store.selectTask('task-draft')
    await settle()
    const submitDraft = wrapper.find('[data-testid="tasks-submit"]')
    expect(submitDraft.attributes('disabled')).toBeUndefined()
    expect(wrapper.find('[data-testid="tasks-cancel"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="tasks-retry"]').attributes('disabled')).toBeDefined()

    store.selectTask('task-running')
    await settle()
    expect(wrapper.find('[data-testid="tasks-submit"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="tasks-cancel"]').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

})

describe('治理真实页', () => {
  beforeEach(resetBusinessMocks)
  it('资源监控页：GPU 不可用时明确显示本机无 GPU，不编造数值', async () => {
    vi.mocked(api.getMonitoring).mockResolvedValue(fakeMonitoring())
    const wrapper = mountWithPlugins(ResourcesView)
    await settle()
    expect(wrapper.text()).toContain('本机无 GPU（nvidia-smi 不可用）')
    expect(wrapper.text()).toContain('DemoAdapter')
    expect(wrapper.find('[data-testid="monitoring-gpu-unavailable"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('系统页：会话固定身份与用户/审计列表齐全', async () => {
    vi.mocked(api.listUsers).mockResolvedValue({
      users: [fakeAppUser({ id: 'admin', name: '管理员', role: 'admin' }), fakeAppUser()],
    })
    vi.mocked(api.listAuditLogs).mockResolvedValue({ auditLogs: [fakeAuditLog()], total: 1 })
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(SystemView, { global: { plugins: [pinia, router, ElementPlus] } })
    await settle()
    expect(wrapper.text()).toContain('当前身份')
    expect(wrapper.text()).toContain('测试操作员')
    expect(wrapper.text()).toContain('操作员')
    expect(wrapper.text()).toContain('共 1 条')
    expect(wrapper.text()).toContain('需要更换身份时，请先退出平台登录')
    expect(wrapper.find('[aria-label="切换当前身份"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('设为当前身份')

    const store = useSystemStore()
    store.selectUser('user-1')
    await settle()
    expect(wrapper.text()).toContain('测试操作员')
    wrapper.unmount()
  })
})

describe('P17 测评页（EvaluationView）', () => {
  it('空态明确显示“尚未测评”，不编造结果', async () => {
    vi.mocked(api.listMetrics).mockResolvedValue({ metrics: [] })
    vi.mocked(api.listEvaluationRules).mockResolvedValue({ evaluationRules: [] })
    vi.mocked(api.listEvaluations).mockResolvedValue({ evaluations: [] })
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(EvaluationView, { global: { plugins: [pinia, router, ElementPlus] } })
    await settle()
    expect(wrapper.text()).toContain('测评')
    expect(wrapper.text()).toContain('尚未测评')
    wrapper.unmount()
  })

  it('测评列表：行点击后详情显示结论/规则版本/无法判定项与缺失说明', async () => {
    vi.mocked(api.listMetrics).mockResolvedValue({ metrics: [fakeMetricDefinition()] })
    vi.mocked(api.listEvaluationRules).mockResolvedValue({ evaluationRules: [fakeEvaluationRule()] })
    vi.mocked(api.listEvaluations).mockResolvedValue({ evaluations: [fakeEvaluation()] })
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(EvaluationView, { global: { plugins: [pinia, router, ElementPlus] } })
    await settle()
    expect(wrapper.text()).toContain('run-1')
    expect(wrapper.text()).toContain('v1')

    const store = useEvaluationStore()
    store.selectEvaluation('eval-1')
    await settle()
    expect(wrapper.text()).toContain('测评报告')
    expect(wrapper.text()).toContain('通过')
    // 无法判定项（制动距离比）明确标出并说明缺什么数据。
    expect(wrapper.text()).toContain('无法判定')
    expect(wrapper.text()).toContain('未观测到制动到停的制动段')
    // 完整性检查项列出。
    expect(wrapper.text()).toContain('回放帧')
    expect(wrapper.text()).toContain('BSM')
    wrapper.unmount()
  })

  it('指标定义/规则版本页签：列出定义与规则版本', async () => {
    vi.mocked(api.listMetrics).mockResolvedValue({ metrics: [fakeMetricDefinition()] })
    vi.mocked(api.listEvaluationRules).mockResolvedValue({ evaluationRules: [fakeEvaluationRule()] })
    vi.mocked(api.listEvaluations).mockResolvedValue({ evaluations: [] })
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(EvaluationView, { global: { plugins: [pinia, router, ElementPlus] } })
    await settle()
    const tabs = wrapper.findAll('.el-tabs__item')
    expect(tabs.length).toBeGreaterThanOrEqual(3)
    await tabs[1].trigger('click')
    await settle()
    expect(wrapper.text()).toContain('碰撞总数')
    expect(wrapper.text()).toContain('指标定义列表')
    await tabs[2].trigger('click')
    await settle()
    expect(wrapper.text()).toContain('规则版本列表')
    expect(wrapper.text()).toContain('默认规则 v1')
    wrapper.unmount()
  })
})

function mockDataCenterEmpty() {
    vi.mocked(api.getDataCenterOverview).mockResolvedValue(fakeDataCenterOverview())
    vi.mocked(api.listCatalog).mockResolvedValue({ entries: [], total: 0, limit: 50, offset: 0 })
    vi.mocked(api.listArchivePolicies).mockResolvedValue({ archivePolicies: [], total: 0 })
    vi.mocked(api.listArchives).mockResolvedValue({ archives: [], total: 0, limit: 50, offset: 0 })
    vi.mocked(api.listExports).mockResolvedValue({ exports: [], total: 0, limit: 50, offset: 0 })
  }

async function mountReportsWithDataCenter() {
    vi.mocked(api.listMetrics).mockResolvedValue({ metrics: [] })
    vi.mocked(api.listEvaluationRules).mockResolvedValue({ evaluationRules: [] })
    vi.mocked(api.listEvaluations).mockResolvedValue({ evaluations: [] })
    mockDataCenterEmpty()
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(DataCenterView, { global: { plugins: [pinia, router, ElementPlus] } })
    await settle()
    return wrapper
  }

describe('数据中心独立查询', () => {
  it('Run 原始数据链接只读筛选编目，路由更新后自动切换 Run', async () => {
    await router.push('/data-center?runId=run-A')
    const wrapper = await mountReportsWithDataCenter()
    expect(api.listCatalog).toHaveBeenLastCalledWith({ runId: 'run-A', limit: 50 })
    await router.push('/data-center?runId=run-B')
    await settle()
    expect(api.listCatalog).toHaveBeenLastCalledWith(expect.objectContaining({ runId: 'run-B' }))
    expect(api.archiveRun).not.toHaveBeenCalled()
    expect(api.createExport).not.toHaveBeenCalled()
    wrapper.unmount()
    await router.push('/data-center')
  })

  it('数据中心页签：总览/编目/关联链/导出/归档/清理六区齐全', async () => {
    const wrapper = await mountReportsWithDataCenter()
    expect(wrapper.text()).toContain('数据总览')
    expect(wrapper.text()).toContain('编目查询')
    expect(wrapper.text()).toContain('关联链')
    expect(wrapper.text()).toContain('导出向导')
    expect(wrapper.text()).toContain('归档策略')
    expect(wrapper.text()).toContain('清理')
    // 总览九类计数（指标 29）真实呈现。
    expect(wrapper.text()).toContain('指标')
    wrapper.unmount()
  })

  it('编目空态明确显示“该范围无记录”，不编造数据', async () => {
    const wrapper = await mountReportsWithDataCenter()
    expect(wrapper.text()).toContain('该范围无记录')
    wrapper.unmount()
  })

})

describe('数据中心证据与清理', () => {
  it('关联链：缺失环节明确标“缺失”，不编造', async () => {
    vi.mocked(api.getLineage).mockResolvedValue(fakeLineage())
    const wrapper = await mountReportsWithDataCenter()
    const store = useDataCenterStore()
    await store.loadLineage('run-1')
    await settle()
    expect(wrapper.text()).toContain('缺失')
    expect(wrapper.text()).toContain('无任务绑定该 Run')
    expect(wrapper.text()).toContain('Run 未绑定算法')
    wrapper.unmount()
  })

  it('导出：缺失项在作业记录里明示', async () => {
    vi.mocked(api.createExport).mockResolvedValue(
      fakeExportJob({ format: 'trajectory', recordCount: 0,
                      missing: ['Run run-9 无回放归档，轨迹缺失'] }))
    const wrapper = await mountReportsWithDataCenter()
    const store = useDataCenterStore()
    await store.createExport({ runId: 'run-9' }, 'trajectory')
    await settle()
    expect(wrapper.text()).toContain('缺失项')
    expect(wrapper.text()).toContain('无回放归档')
    wrapper.unmount()
  })

  it('清理：先看影响汇总，再确认执行', async () => {
    vi.mocked(api.cleanupDataCenter).mockResolvedValueOnce(
      fakeCleanupResult({ dryRun: true, executed: false }))
    const wrapper = await mountReportsWithDataCenter()
    const store = useDataCenterStore()
    await store.previewCleanup()
    await settle()
    expect(wrapper.text()).toContain('将删除 1 条过期归档清单')
    wrapper.unmount()
  })
})
