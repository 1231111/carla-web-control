import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../../../api'
import { fakeEvaluation, fakeEvaluationRule, fakeExportJob, fakeMetricDefinition } from '../../../test-helpers'
import { AwDialog } from '../../../shared/components'
import { useEvaluationStore } from '../stores/evaluation'
import EvaluationView from './EvaluationView.vue'
import ReportsView from '../../reports/views/ReportsView.vue'
import { routeLocationKey } from 'vue-router'

vi.mock('../../../api', () => ({ api: {
  listMetrics: vi.fn(), listEvaluationRules: vi.fn(), listEvaluations: vi.fn(),
  createMetric: vi.fn(), updateMetric: vi.fn(), createEvaluationRule: vi.fn(),
  evaluateRun: vi.fn(), getTaskEvaluation: vi.fn(), createExport: vi.fn(), downloadExport: vi.fn(),
} }))
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.listMetrics).mockResolvedValue({ metrics: [fakeMetricDefinition()] })
  vi.mocked(api.listEvaluationRules).mockResolvedValue({ evaluationRules: [fakeEvaluationRule()] })
  vi.mocked(api.listEvaluations).mockResolvedValue({ evaluations: [fakeEvaluation()] })
})
afterEach(() => { document.body.innerHTML = '' })

describe('测评独立页面', () => {
  it('保留总体结论并隔离不属于所选 Run 的制动报告', async () => {
    const item = fakeEvaluation({ runId: 'run-A', emergencyStop: {
      runId: 'run-A', controller: 'carla-emergency-stop/v1', productionAccepted: false,
      accuracy: 'missing-independent-reference', status: 'incomplete', reason: '碰撞证据缺失', curve: [],
    } })
    const other = { ...item, runId: 'run-B', id: 'other' }
    vi.mocked(api.listEvaluations).mockResolvedValueOnce({ evaluations: [item, other] })
    const wrapper = mount(EvaluationView, { props: { section: 'results' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    useEvaluationStore().selectEvaluation(item.id)
    await flushPromises()
    expect(wrapper.get('[data-testid="brake-report"]').text()).toContain('碰撞证据缺失')
    expect(wrapper.text()).toContain('总体结论')
    useEvaluationStore().selectEvaluation(other.id)
    await flushPromises()
    expect(wrapper.find('[data-testid="brake-report"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('制动报告缺少与当前 Run 一致的证据')
    wrapper.unmount()
  })

  it('未改变激光雷达输入的脏污故障不能被报告为已生效', async () => {
    const item = fakeEvaluation({ sensorFaultCoverage: {
      plan: { schemaVersion: 'aw-hil.sensor-fault/1', kind: 'lidar', effect: 'soiling',
        transmission: 0.65, startStep: 5, length: 1 },
      planSha256: '1'.repeat(64), evidenceSha256: '2'.repeat(64),
      status: 'no-effect', scheduledSteps: 1, reachedSteps: 1, observedSteps: 1, missingSteps: 0, changedSteps: 0,
      unchangedSteps: 1, interceptedSteps: 0, deliveredSteps: 1, safeStopSteps: 0,
    } })
    vi.mocked(api.listEvaluations).mockResolvedValueOnce({ evaluations: [item] })
    const wrapper = mount(EvaluationView, { props: { section: 'results' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    useEvaluationStore().selectEvaluation(item.id)
    await flushPromises()
    const text = wrapper.get('[data-testid="sensor-fault-evidence"]').text()
    expect(text).toContain('未观察到预期变化')
    expect(text).toContain('全视场反射强度 × 0.65')
    expect(text).toContain('未改变 1')
    expect(text).not.toContain('注入执行已核验')
    wrapper.unmount()
  })
  it('分开显示前进帧夹角统计、低速缺测和质心证据限制', async () => {
    const item = fakeEvaluation({ bodyVelocityAngle: {
      referencePoint: 'carla-actor-origin-estimate', minimumAbsLongitudinalMps: 1,
      centerOfMassSideslipDeg: null, centerOfMassMissingReason: 'actor-velocity-reference-unverified',
      status: 'partial', expectedFrames: 10, forwardFrames: 6, reverseFrames: 1, lowLongitudinalFrames: 1,
      stationaryFrames: 1, missingFrames: 1, invalidFrames: 0, peakAbsDeg: 5.2, peakFrame: 987, rmsDeg: 3.282,
    } })
    vi.mocked(api.listEvaluations).mockResolvedValueOnce({ evaluations: [item] })
    const wrapper = mount(EvaluationView, { props: { section: 'results' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    useEvaluationStore().selectEvaluation(item.id)
    await flushPromises()
    const text = wrapper.get('[data-testid="body-velocity-summary"]').text()
    expect(text).toContain('记录不完整')
    expect(text).toContain('5.200°（原生帧 987）')
    expect(text).toContain('3.282°')
    expect(text).toContain('逆向 1 帧')
    expect(text).toContain('质心侧偏角缺测')
    wrapper.unmount()
  })
  it('从任务进入时按 Run 查询并展示历史冻结证据，不取代为当前服务版本', async () => {
    const item = fakeEvaluation({ capabilityEvidence: {
      simulationSnapshotHash: 'e'.repeat(64), ruleSource: 'frozen',
      registry: {
        version: 'historical', sha256: 'b'.repeat(64), productionAccepted: false,
        capabilities: [{ id: 'B1138', clause: 'B1138', productPath: '/vehicles', version: 'v1',
          status: 'partial', evidenceLevel: 'native-observation', limitations: ['缺实测留出集'],
          engineApplication: '绑定车辆', readback: '原生质量' }],
        modes: [{ id: 'single-ai', status: 'partial', reason: 'SIL' },
          { id: 'multi-vut', status: 'blocked', reason: '等待实跑' },
          { id: 'hil', status: 'blocked', reason: '缺控制器' }],
      },
    } })
    vi.mocked(api.listEvaluations).mockResolvedValueOnce({ evaluations: [item] })
    const page = mount(ReportsView, { global: { plugins: [createPinia(), ElementPlus],
      stubs: { RouterLink: true },
      provide: { [routeLocationKey as symbol]: { meta: { module: 'reports' }, query: { runId: item.runId } } } } })
    await flushPromises()
    expect(api.listEvaluations).toHaveBeenCalledWith({ runId: item.runId })
    const evidence = page.get('[data-testid="capability-evidence"]').text()
    expect(evidence).toContain('historical')
    expect(evidence).toContain('缺实测留出集')
    expect(evidence).toContain('尚未通过生产验收')
    expect(page.text()).toContain('e'.repeat(64))
    page.unmount()
  })

  it('结果页只加载记录，不夹带指标/规则编辑或数据中心', async () => {
    const wrapper = mount(EvaluationView, { props: { section: 'results' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    expect(api.listEvaluations).toHaveBeenCalledTimes(1)
    expect(api.listMetrics).not.toHaveBeenCalled()
    expect(api.listEvaluationRules).not.toHaveBeenCalled()
    expect(wrapper.find('.page-title').text()).toBe('测评结果')
    expect(wrapper.find('.el-tabs').exists()).toBe(false)
    expect(wrapper.find('[data-testid="metrics-panel"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('数据中心')
    wrapper.unmount()
  })

  it('指标切到规则页按需取数据并关闭旧表单、清除选中', async () => {
    const wrapper = mount(EvaluationView, { props: { section: 'metrics' }, global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    expect(api.listMetrics).toHaveBeenCalledTimes(1)
    expect(api.listEvaluations).not.toHaveBeenCalled()
    const store = useEvaluationStore()
    store.selectMetric('safety.collisions')
    await flushPromises()
    await wrapper.find('[data-testid="metrics-edit-threshold"]').trigger('click')
    await wrapper.setProps({ section: 'rules' })
    await flushPromises()
    expect(store.selectedMetricId).toBeNull()
    expect(wrapper.findAllComponents(AwDialog).every(d => d.props('modelValue') === false)).toBe(true)
    expect(api.listEvaluationRules).toHaveBeenCalledTimes(1)
    expect(api.listMetrics).toHaveBeenCalledTimes(2)
    expect(wrapper.find('.page-title').text()).toBe('测评规则')
    expect(wrapper.find('[data-testid="rules-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="metrics-panel"]').exists()).toBe(false)
    wrapper.unmount()
  })
})

describe('测评报告页（测评已并入页签）', () => {
  it('共享测评记录及详情，测评入口与指标规则页签同页', async () => {
    const wrapper = mount(ReportsView, { global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    useEvaluationStore().selectEvaluation('eval-1')
    await flushPromises()
    expect(wrapper.find('.page-title').text()).toBe('测评报告')
    expect(wrapper.find('[data-testid="evaluation-detail"]').text()).toContain('无法判定')
    expect(wrapper.find('[data-testid="evaluation-detail"]').text()).toContain('制动距离比')
    expect(wrapper.find('[data-testid="evaluation-evaluate"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="evaluation-reevaluate"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="evaluation-task-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="report-export-pdf"]').exists()).toBe(true)
    expect(api.evaluateRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('加载失败显示错误，不把请求失败标为尚未测评', async () => {
    vi.mocked(api.listEvaluations).mockRejectedValueOnce(new Error('报告服务暂时不可用'))
    const wrapper = mount(ReportsView, { global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('报告服务暂时不可用')
    expect(wrapper.text()).not.toContain('尚未测评')
    wrapper.unmount()
  })

  it('按Run调用真实导出契约并显示缺失项，不把缺失判为通过', async () => {
    const job = fakeExportJob({ missing: ['缺少某传感器归档'] })
    vi.mocked(api.createExport).mockResolvedValue(job)
    vi.mocked(api.downloadExport).mockResolvedValue(undefined)
    const wrapper = mount(ReportsView, { global: { plugins: [createPinia(), ElementPlus] } })
    await flushPromises()
    useEvaluationStore().selectEvaluation('eval-1')
    await flushPromises()
    await wrapper.find('[data-testid="report-export-pdf"]').trigger('click')
    await flushPromises()
    expect(api.createExport).toHaveBeenCalledWith({ scope: { runId: 'run-1' }, format: 'pdf' })
    expect(api.downloadExport).toHaveBeenCalledWith(job)
    expect(wrapper.find('[data-testid="report-export-notice"]').text()).toContain('缺少某传感器归档')
    expect(wrapper.text()).toContain('不是单条测评版本的导出')
    wrapper.unmount()
  })
})
