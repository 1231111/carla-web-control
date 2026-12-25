import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import { fakeManagedResource, fakeProject, fakeTestPlan, fakeTestTask } from '../../../test-helpers'
import { nativeDynamicsSettings } from '../../resource-library/nativeMass'
import { AwDialog, AwInput, AwSelect } from '../../../shared/components'
import { useTasksStore } from '../stores/tasks'
import TasksView from './TasksView.vue'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({ api: {
  listProjects: vi.fn(), listScenarios: vi.fn(), listAlgorithms: vi.fn(),
  listTestPlans: vi.fn(), listTestTasks: vi.fn(), listScenarioVersions: vi.fn(),
  createTestPlan: vi.fn(), updateTestPlan: vi.fn(), deleteTestPlan: vi.fn(), createTestTask: vi.fn(), updateTestTask: vi.fn(), listResources: vi.fn(), generateTasksFromPlan: vi.fn(),
  getTestTask: vi.fn(), submitTestTask: vi.fn(), cancelTestTask: vi.fn(), retryTestTask: vi.fn(),
  getTestTaskPreflight: vi.fn(),
} }))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.listProjects).mockResolvedValue({ projects: [fakeProject()] })
  vi.mocked(api.listScenarios).mockResolvedValue({ scenarios: [] })
  vi.mocked(api.listAlgorithms).mockResolvedValue({ algorithms: [] })
  vi.mocked(api.listTestPlans).mockResolvedValue({ testPlans: [fakeTestPlan()] })
  vi.mocked(api.listTestTasks).mockResolvedValue({ testTasks: [fakeTestTask()] })
  vi.mocked(api.listResources).mockResolvedValue({ resources: [fakeManagedResource({ id: 'dyn-1', version: 2,
    config: nativeDynamicsSettings('tesla-model3', { massKg: 1900 }, '用户填写 · 合成') as unknown as Record<string, unknown> })] })
})
afterEach(() => { document.body.innerHTML = '' })

function taskRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: ['', 'tasks', 'test-plans', 'projects', 'reports', 'data-center', 'panel-control'].map(module => ({
      path: '/' + module, component: TasksView, meta: { module },
    })),
  })
}

describe('测试计划与任务独立页面', () => {
  it('单车制动任务只从已归档的完整 Run 进入复测，不触发普通任务提交或重试', async () => {
    const router = taskRouter()
    await router.push('/tasks?select=task-1')
    const task = fakeTestTask({ executionConfig: { executionTarget: 'carla-gateway', mode: 'single-ai',
      brakeTest: { schemaVersion: 'aw-hil.stop-test/1', baselineRunId: 'run-A' } } })
    task.aggregation.runs.push({ runId: 'run-B', state: 'STOPPED', dataStatus: 'complete' },
      { runId: 'run-C', state: 'STOPPED', dataStatus: 'incomplete' })
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({ testTasks: [task] })
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), router, ElementPlus] } })
    await flushPromises()
    expect(wrapper.get('a[href="/reports?runId=run-A"]').text()).toBe('查看基准报告')
    expect(wrapper.get('a[href="/?panel=replay&runId=run-B"]').text()).toBe('查看回放')
    expect(wrapper.get('a[href="/?baselineRunId=run-B#brake-trial"]').text()).toBe('从本次复测')
    expect(wrapper.find('a[href="/?baselineRunId=run-C#brake-trial"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="tasks-submit"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="tasks-retry"]').exists()).toBe(false)
    expect(api.submitTestTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('项目筛选可通过地址复用至计划，Run 可定位报告与原始数据', async () => {
    const router = taskRouter()
    await router.push('/tasks?projectId=proj-1')
    const task = fakeTestTask({ executionConfig: { executionTarget: 'carla-gateway', mode: 'single-ai' } })
    task.aggregation.runs.push({ runId: 'run-A', state: 'COMPLETED', dataStatus: 'complete' })
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({ testTasks: [task] })
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), router, ElementPlus] } })
    await flushPromises()
    expect(api.listTestTasks).toHaveBeenCalledWith({ projectId: 'proj-1' })
    expect(wrapper.get('a[href="/projects?projectId=proj-1"]').text()).toBe('管理项目')
    useTasksStore().selectTask('task-1')
    await flushPromises()
    expect(wrapper.get('[data-testid="task-open-workbench"]').attributes('href')).toBe('/?taskId=task-1')
    expect(wrapper.get('a[href="/?panel=control"]').text()).toContain('初始化状态')
    expect(wrapper.get('a[href="/reports?runId=run-A"]').text()).toBe('测评报告')
    expect(wrapper.get('a[href="/data-center?runId=run-A"]').text()).toBe('原始数据')
    await router.push('/tasks?projectId=proj-2')
    await flushPromises()
    expect(useTasksStore().selectedTask).toBeNull()
    expect(api.listTestTasks).toHaveBeenLastCalledWith({ projectId: 'proj-2' })
    expect(wrapper.text()).not.toContain('演示测试任务')
    expect(api.submitTestTask).not.toHaveBeenCalled()
    expect(api.getTestTaskPreflight).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('从工作台打开新建任务，刷新不重复打开且不自动提交', async () => {
    const router = taskRouter()
    await router.push('/tasks?create=1')
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), router, ElementPlus] } })
    await flushPromises()
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '新建测试任务')!
    expect(dialog.props('modelValue')).toBe(true)
    await dialog.vm.$emit('update:modelValue', false)
    await wrapper.get('[data-testid="tasks-refresh"]').trigger('click')
    await flushPromises()
    expect(dialog.props('modelValue')).toBe(false)
    expect(api.createTestTask).not.toHaveBeenCalled()
    expect(api.submitTestTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('搜索定位任务只读，切换项目只请求任务与计划，不重拉项目/算法/场景', async () => {
    const router = taskRouter()
    await router.push('/tasks?select=task-1')
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), router, ElementPlus] } })
    await flushPromises()
    expect(wrapper.get('[data-testid="tasks-detail"]').text()).toContain('演示测试任务')
    const filter = wrapper.getComponent(AwSelect)
    filter.vm.$emit('update:modelValue', 'proj-1')
    filter.vm.$emit('change', 'proj-1')
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe('/tasks?projectId=proj-1')
    expect(api.listTestTasks).toHaveBeenLastCalledWith({ projectId: 'proj-1' })
    expect(api.listTestPlans).toHaveBeenLastCalledWith({ projectId: 'proj-1' })
    expect(api.listProjects).toHaveBeenCalledTimes(1)
    expect(api.listAlgorithms).toHaveBeenCalledTimes(1)
    expect(api.listScenarios).toHaveBeenCalledTimes(1)
    await router.push('/tasks?select=missing')
    await flushPromises()
    expect(api.listTestTasks).toHaveBeenLastCalledWith({})
    expect(wrapper.text()).toContain('未找到对应的测试任务')
    expect(wrapper.find('[data-testid="tasks-detail"]').exists()).toBe(false)
    expect(api.submitTestTask).not.toHaveBeenCalled()
    expect(api.getTestTaskPreflight).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('计划页只取计划及项目，不拉任务/算法，不出现任务执行入口', async () => {
    const wrapper = mount(TasksView, { props: { section: 'plans' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    expect(wrapper.find('.page-title').text()).toBe('测试计划')
    expect(wrapper.find('[data-testid="plans-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="tasks-panel"]').exists()).toBe(false)
    expect(wrapper.find('.el-tabs').exists()).toBe(false)
    expect(api.listTestPlans).toHaveBeenCalledTimes(1)
    expect(api.listTestTasks).not.toHaveBeenCalled()
    expect(api.listAlgorithms).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('计划切到任务清除选择和表单，任务页加载其必需引用但不展示计划面板', async () => {
    const wrapper = mount(TasksView, { props: { section: 'plans' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    const store = useTasksStore()
    store.selectPlan('plan-1')
    await wrapper.find('[data-testid="plans-new"]').trigger('click')
    await wrapper.setProps({ section: 'tasks' })
    await flushPromises()
    expect(wrapper.find('.page-title').text()).toBe('测试任务')
    expect(store.selectedPlanId).toBeNull()
    expect(wrapper.findAllComponents(AwDialog).every(d => d.props('modelValue') === false)).toBe(true)
    expect(wrapper.find('[data-testid="tasks-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="plans-panel"]').exists()).toBe(false)
    expect(api.listAlgorithms).toHaveBeenCalledTimes(1)
    expect(api.listTestTasks).toHaveBeenCalledTimes(1)
    store.selectTask('task-1')
    await flushPromises()
    expect(wrapper.find('[data-testid="tasks-submit"]').exists()).toBe(true)
    expect(api.submitTestTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('新任务固定 CARLA；保存目标与版本参数，挂载不预检/提交', async () => {
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises(); expect(api.getTestTaskPreflight).not.toHaveBeenCalled(); expect(api.submitTestTask).not.toHaveBeenCalled()
    vi.mocked(api.listScenarioVersions).mockResolvedValue({ versions: [{ id: 'ver-1', version: 'v2' }] } as any)
    vi.mocked(api.createTestTask).mockResolvedValue(fakeTestTask())
    await wrapper.get('[data-testid="tasks-new"]').trigger('click'); await flushPromises()
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '新建测试任务')!
    const target = dialog.findAllComponents(AwSelect).find(s => s.props('ariaLabel') === '测试任务执行目标')!
    expect(target.props('modelValue')).toBe('carla-gateway')
    expect(target.props('options')).toEqual([{ label: 'CARLA 真实引擎网关', value: 'carla-gateway' }])
    await target.vm.$emit('update:modelValue', 'demo')
    const selects = dialog.findAllComponents(AwSelect)
    await selects[0].vm.$emit('update:modelValue', 'proj-1')
    await selects[1].vm.$emit('update:modelValue', 'scenario-1'); await selects[1].vm.$emit('change', 'scenario-1'); await flushPromises()
    await selects[2].vm.$emit('update:modelValue', 'ver-1')
    await selects[3].vm.$emit('update:modelValue', 'algorithm-1')
    const versionInput = dialog.findAllComponents(AwInput).find(i => i.props('placeholder') === '算法版本号（可选，如 2）')!
    await versionInput.vm.$emit('update:modelValue', '2')
    await dialog.vm.$emit('confirm'); await flushPromises()
    expect(api.createTestTask).not.toHaveBeenCalled()
    await dialog.get('[aria-label="动力学档案"]').setValue('dyn-1@2')
    await dialog.vm.$emit('confirm'); await flushPromises()
    expect(api.createTestTask).toHaveBeenLastCalledWith(expect.objectContaining({ projectId: 'proj-1', scenarioVersionId: 'ver-1', algorithmVersionId: 'algorithm-1@v2', executionConfig: expect.objectContaining({ executionTarget: 'carla-gateway', seed: 42, timeScale: 1,
      resourceVersions: [{ type: 'vehicle', id: 'dyn-1', version: 2 }] }) }))

    wrapper.unmount()
  })
  it('旧任务标未声明，预检只读显示逐项检查与候选，不称已运行；切任务清结果', async () => {
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises(); const store = useTasksStore(); store.selectTask('task-1'); await flushPromises()
    expect(wrapper.get('[data-testid="task-execution-target"]').text()).toContain('未声明（兼容旧管理引擎）')
    vi.mocked(api.getTestTaskPreflight).mockResolvedValue({ executionTarget: null, executionReady: false, checkedAt: 100, checks: [{ name: 'execution_target', passed: false, detail: '请声明目标' }, { name: 'gateway_identity', passed: true, detail: 'source matched' }, { name: 'future_check', passed: false, detail: 'future detail' }], binding: { scene: null, algorithm: null, gateway: null } })
    await wrapper.get('[data-testid="tasks-preflight"]').trigger('click'); await flushPromises()
    expect(api.getTestTaskPreflight).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[data-testid="task-preflight-result"]').text()).toContain('请声明目标')
    expect(wrapper.get('[data-testid="task-preflight-result"]').text()).toContain('执行目标')
    expect(wrapper.get('[data-testid="task-preflight-result"]').text()).toContain('世界与传感器来源')
    expect(wrapper.get('[data-testid="task-preflight-result"]').text()).toContain('source matched')
    expect(wrapper.get('[data-testid="task-preflight-result"]').text()).toContain('future_check')
    expect(wrapper.get('[data-testid="task-preflight-verdict"]').text()).toContain('未创建或启动 Run')
    expect(wrapper.text()).toContain('没有已核验的真实网关候选')
    expect(api.submitTestTask).not.toHaveBeenCalled()
    store.selectTask(null); await flushPromises(); expect(wrapper.find('[data-testid="task-preflight-result"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('切换场景时较早版本响应不得覆盖当前场景版本', async () => {
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises(); await wrapper.get('[data-testid="tasks-new"]').trigger('click'); await flushPromises()
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '新建测试任务')!
    const selects = dialog.findAllComponents(AwSelect)
    let finishOld!: (value: any) => void
    vi.mocked(api.listScenarioVersions).mockImplementationOnce(() => new Promise(yes => { finishOld = yes }))
      .mockResolvedValueOnce({ versions: [{ id: 'ver-new', version: 'v3' }] } as any)
    await selects[1].vm.$emit('update:modelValue', 'old-scene'); await selects[1].vm.$emit('change', 'old-scene'); await flushPromises()
    await selects[1].vm.$emit('update:modelValue', 'new-scene'); await selects[1].vm.$emit('change', 'new-scene'); await flushPromises()
    finishOld({ versions: [{ id: 'ver-old', version: 'v2' }] }); await flushPromises()
    expect(selects[2].props('options')).toEqual([{ label: 'v3（ver-new）', value: 'ver-new' }])
    wrapper.unmount()
  })
})

describe('04 开始测试：筛选、空状态与下一步', () => {
  it('关键词与状态筛选只过滤已加载任务，计数如实，清除后恢复', async () => {
    const running = fakeTestTask({ id: 'task-run', name: '高速跟车任务', status: 'running' })
    const draft = fakeTestTask({ id: 'task-draft', name: '路口左转任务', status: 'draft' })
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({ testTasks: [running, draft] })
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    expect(wrapper.get('[data-testid="tasks-count"]').text()).toContain('显示 2 / 共 2')
    const keyword = wrapper.findAllComponents(AwInput).find(i => i.props('ariaLabel') === '搜索测试任务')!
    await keyword.vm.$emit('update:modelValue', '高速')
    await flushPromises()
    expect(wrapper.get('[data-testid="tasks-count"]').text()).toContain('显示 1 / 共 2')
    expect(wrapper.text()).toContain('高速跟车任务')
    expect(wrapper.text()).not.toContain('路口左转任务')
    const status = wrapper.findAllComponents(AwSelect).find(s => s.props('ariaLabel') === '按任务状态过滤')!
    await status.vm.$emit('update:modelValue', 'draft')
    await flushPromises()
    expect(wrapper.get('[data-testid="tasks-empty"]').text()).toContain('没有匹配的测试任务')
    await wrapper.get('[data-testid="tasks-empty-clear"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="tasks-count"]').text()).toContain('显示 2 / 共 2')
    expect(api.listTestTasks).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('无任务时空状态直接给新建入口；加载失败给重新加载而非新建', async () => {
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({ testTasks: [] })
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    expect(wrapper.get('[data-testid="tasks-empty"]').text()).toContain('暂无测试任务')
    await wrapper.get('[data-testid="tasks-empty-new"]').trigger('click')
    await flushPromises()
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '新建测试任务')!
    expect(dialog.props('modelValue')).toBe(true)
    wrapper.unmount()
  })

  it('四车任务 Run 也可进原始数据，详情下一步带 runId 到报告与数据', async () => {
    const router = taskRouter()
    await router.push('/tasks?select=task-1')
    const task = fakeTestTask({ status: 'incomplete',
      executionConfig: { executionTarget: 'carla-gateway', mode: 'multi-vut' } })
    task.aggregation.runs.push({ runId: 'run-fleet', state: 'COMPLETED', dataStatus: 'complete' })
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({ testTasks: [task] })
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), router, ElementPlus] } })
    await flushPromises()
    expect(wrapper.get('[data-testid="task-next-report"]').attributes('href'))
      .toBe('/reports?mode=multi-vut&runId=run-fleet')
    expect(wrapper.get('[data-testid="task-next-data"]').attributes('href'))
      .toBe('/data-center?runId=run-fleet')
    expect(wrapper.findAll('a[href="/data-center?runId=run-fleet"]').length).toBeGreaterThanOrEqual(2)
    // 数据不完整不得与草稿同色：警告色标签
    expect(wrapper.get('[data-testid="tasks-detail"] .el-tag').classes()).toContain('el-tag--warning')
    wrapper.unmount()
  })

  it('计划生成任务：未绑定拦截，统一档案补齐用例并冻结绑定（后端全有或全无）', async () => {
    const plan = fakeTestPlan({ cases: [{ scenarioVersionId: 'ver-1' }, { scenarioVersionId: 'ver-2' }] })
    vi.mocked(api.listTestPlans).mockResolvedValue({ testPlans: [plan] })
    vi.mocked(api.generateTasksFromPlan).mockResolvedValue({ testPlanId: 'plan-1', count: 2, tasks: [fakeTestTask(), fakeTestTask({ id: 'task-2' })] } as any)
    const wrapper = mount(TasksView, { props: { section: 'plans' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    useTasksStore().selectPlan('plan-1')
    await flushPromises()
    await wrapper.get('[data-testid="plans-generate"]').trigger('click')
    await flushPromises()
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '由计划生成任务')!
    expect(dialog.props('modelValue')).toBe(true)
    await dialog.vm.$emit('confirm'); await flushPromises()
    expect(api.generateTasksFromPlan).not.toHaveBeenCalled()
    await dialog.get('[aria-label="统一动力学档案"]').setValue('dyn-1@2')
    await dialog.vm.$emit('confirm'); await flushPromises()
    expect(api.generateTasksFromPlan).toHaveBeenCalledOnce()
    const [planId, input] = vi.mocked(api.generateTasksFromPlan).mock.calls[0]
    expect(planId).toBe('plan-1')
    expect(input!.executionConfig).toEqual(expect.objectContaining({
      resourceVersions: [{ type: 'vehicle', id: 'dyn-1', version: 2 }],
      dynamicsBinding: expect.objectContaining({ mode: 'single' }),
    }))
    wrapper.unmount()
  })

  it('编辑草稿任务保留未知 executionConfig 并替换动力学冻结绑定', async () => {
    const task = fakeTestTask({ executionConfig: {
      executionTarget: 'carla-gateway', npcCount: 8, seed: 42, timeScale: 1,
      customFlag: 'keep-me', resourceVersions: [{ type: 'sensor', id: 'sen-1', version: 3 }],
    } })
    vi.mocked(api.listTestTasks).mockResolvedValue({ testTasks: [task] })
    vi.mocked(api.updateTestTask).mockResolvedValue(task as any)
    const router = taskRouter()
    await router.push('/tasks?select=task-1')
    const wrapper = mount(TasksView, { props: { section: 'tasks' }, global: { plugins: [createPinia(), router, ElementPlus] } })
    await flushPromises()
    await wrapper.get('[data-testid="tasks-edit"]').trigger('click')
    await flushPromises()
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '编辑测试任务')!
    expect(dialog.props('modelValue')).toBe(true)
    await dialog.vm.$emit('confirm'); await flushPromises()
    expect(api.updateTestTask).not.toHaveBeenCalled()
    await dialog.get('[aria-label="动力学档案"]').setValue('dyn-1@2')
    await dialog.vm.$emit('confirm'); await flushPromises()
    expect(api.updateTestTask).toHaveBeenCalledOnce()
    const [id, input] = vi.mocked(api.updateTestTask).mock.calls[0]
    expect(id).toBe('task-1')
    expect(input!.expectedUpdatedAt).toBe('2026-12-01T00:00:00Z')
    expect(input!.executionConfig).toEqual(expect.objectContaining({
      customFlag: 'keep-me',
      resourceVersions: [
        { type: 'vehicle', id: 'dyn-1', version: 2 },
        { type: 'sensor', id: 'sen-1', version: 3 },
      ],
    }))
    wrapper.unmount()
  })
})
