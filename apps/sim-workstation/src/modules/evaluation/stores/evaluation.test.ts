/**
 * src/modules/evaluation/stores/evaluation.test.ts — P17 测评 store 测试：
 * 标签/规则文案、列表加载、版本化更新、测评/重评、任务汇总。
 * 判定逻辑本身在后端 evaluation.py，本文件只测前端 store 的展示与状态流转。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import {
  useEvaluationStore, categoryLabel, dataStatusLabel, metricValueText,
  resultLabel, ruleText, verdictLabel, verdictStatus,
} from './evaluation'
import { fakeEvaluation, fakeEvaluationRule, fakeMetricDefinition } from '../../../test-helpers'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: {
    listMetrics: vi.fn(),
    createMetric: vi.fn(),
    updateMetric: vi.fn(),
    listEvaluationRules: vi.fn(),
    createEvaluationRule: vi.fn(),
    listEvaluations: vi.fn(),
    evaluateRun: vi.fn(),
    getTaskEvaluation: vi.fn(),
  },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

const mockedApi = vi.mocked(api)

function freshStore() {
  setActivePinia(createPinia())
  return useEvaluationStore()
}

describe('测评标签', () => {
  it('verdictLabel：passed/failed/incomplete/not_evaluated', () => {
    expect(verdictLabel('passed')).toBe('通过')
    expect(verdictLabel('failed')).toBe('不通过')
    expect(verdictLabel('incomplete')).toBe('不完整')
    expect(verdictLabel('not_evaluated')).toBe('尚未测评')
  })

  it('verdictStatus：不完整/未测评为 warning，绝不显示通过', () => {
    expect(verdictStatus('passed')).toBe('success')
    expect(verdictStatus('failed')).toBe('danger')
    expect(verdictStatus('incomplete')).toBe('warning')
    expect(verdictStatus('not_evaluated')).toBe('warning')
  })

  it('resultLabel / dataStatusLabel：inconclusive 与缺失明确标出', () => {
    expect(resultLabel('inconclusive')).toBe('无法判定')
    expect(resultLabel('passed')).toBe('通过')
    expect(dataStatusLabel('missing')).toBe('缺失')
    expect(dataStatusLabel('incomplete')).toBe('不完整')
    expect(dataStatusLabel('complete')).toBe('完整')
  })

  it('ruleText：eq/le/ge/abs_dev_le', () => {
    expect(ruleText('eq', 0, '次')).toBe('= 0 次')
    expect(ruleText('le', 60, '°/s')).toBe('≤ 60 °/s')
    expect(ruleText('ge', 2, 's')).toBe('≥ 2 s')
    expect(ruleText('abs_dev_le', 0.05, '比率')).toBe('与 1 的偏差 ≤ 0.05')
  })

  it('metricValueText：缺失为 —', () => {
    expect(metricValueText(null)).toBe('—')
    expect(metricValueText(2)).toBe('2')
    expect(metricValueText(4.1234)).toBe('4.123')
  })

  it('categoryLabel', () => {
    expect(categoryLabel('safety')).toBe('安全')
    expect(categoryLabel('dynamics')).toBe('动力学')
    expect(categoryLabel('system')).toBe('系统资源')
  })
})

describe('测评 store', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('loadMetrics/loadRules/loadEvaluations：列表进入 store；缺失字段回落为空数组', async () => {
    const store = freshStore()
    mockedApi.listMetrics.mockResolvedValue({ metrics: [fakeMetricDefinition()] })
    mockedApi.listEvaluationRules.mockResolvedValue({ evaluationRules: [fakeEvaluationRule()] })
    mockedApi.listEvaluations.mockResolvedValue({ evaluations: [fakeEvaluation()] })
    await store.loadMetrics()
    await store.loadRules()
    await store.loadEvaluations()
    expect(store.metrics).toHaveLength(1)
    expect(store.rules).toHaveLength(1)
    expect(store.evaluations).toHaveLength(1)
    expect(store.selectedEvaluation).toBeNull()

    mockedApi.listMetrics.mockResolvedValue({} as never)
    mockedApi.listEvaluations.mockResolvedValue({} as never)
    await store.loadMetrics()
    await store.loadEvaluations()
    expect(store.metrics).toEqual([])
    expect(store.evaluations).toEqual([])
  })

  it('updateMetric：改阈值返回新版本记录替换旧版（旧版由后端保留）', async () => {
    const store = freshStore()
    mockedApi.listMetrics.mockResolvedValue({ metrics: [fakeMetricDefinition()] })
    await store.loadMetrics()
    const updated = fakeMetricDefinition({ threshold: 1, version: 2 })
    mockedApi.updateMetric.mockResolvedValue(updated)
    await store.updateMetric('safety.collisions', { threshold: 1 })
    expect(store.metrics).toHaveLength(1)
    expect(store.metrics[0].version).toBe(2)
    expect(store.metrics[0].threshold).toBe(1)
  })

  it('createRule：新规则置顶；latestRule 取版本号最大者', async () => {
    const store = freshStore()
    mockedApi.listEvaluationRules.mockResolvedValue({ evaluationRules: [fakeEvaluationRule()] })
    await store.loadRules()
    expect(store.latestRule?.version).toBe('v1')
    const ruleV2 = fakeEvaluationRule({ id: 'rule-2', version: 'v2' })
    mockedApi.createEvaluationRule.mockResolvedValue(ruleV2)
    await store.createRule({ metrics: ['safety.collisions'], required: ['safety.collisions'] })
    expect(store.latestRule?.version).toBe('v2')
    expect(store.rules[0].id).toBe('rule-2')
  })

  it('evaluateRun：新记录置顶并选中；重评不覆盖旧记录（列表长度 +1）', async () => {
    const store = freshStore()
    mockedApi.listEvaluations.mockResolvedValue({ evaluations: [fakeEvaluation()] })
    await store.loadEvaluations()
    const re = fakeEvaluation({ id: 'eval-2', verdict: 'incomplete' })
    mockedApi.evaluateRun.mockResolvedValue(re)
    await store.evaluateRun('run-1')
    expect(store.evaluations).toHaveLength(2)
    expect(store.evaluations[0].id).toBe('eval-2')
    expect(store.selectedEvaluationId).toBe('eval-2')
    expect(store.selectedEvaluation?.verdict).toBe('incomplete')
  })

  it('loadTaskEvaluation：汇总进入 store，verdict 为 not_evaluated 时仍保留', async () => {
    const store = freshStore()
    mockedApi.getTaskEvaluation.mockResolvedValue({
      taskId: 'task-1', verdict: 'not_evaluated', totalRuns: 1, evaluatedRuns: 0,
      runs: [{ runId: 'run-1', evaluationId: null, verdict: 'not_evaluated', counts: null, ruleVersion: null, createdAt: null }],
    })
    const res = await store.loadTaskEvaluation('task-1')
    expect(res.verdict).toBe('not_evaluated')
    expect(store.taskSummary?.totalRuns).toBe(1)
    expect(store.taskSummary?.evaluatedRuns).toBe(0)
  })

  it('加载失败：error 记录且 loading 复位', async () => {
    const store = freshStore()
    mockedApi.listMetrics.mockRejectedValue(new Error('后端不可达'))
    await expect(store.loadMetrics()).rejects.toThrow('后端不可达')
    expect(store.error).toContain('后端不可达')
    expect(store.loading).toBe(false)
  })
})
