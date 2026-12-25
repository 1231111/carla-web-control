/**
 * src/modules/evaluation/stores/evaluation.ts — P17 测评：指标定义、规则版本、
 * 测评记录与任务级汇总 store。判定结果只展示后端算出的真实值；缺失数据
 * 一律标“无法判定”，绝不默认通过（铁律，见后端 evaluation.py）。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/index'
import type { StatusKind } from '../../../shared/components'
import type { Evaluation, EvaluationRule, EvaluationVerdict, MetricDefinition, MetricResult, TaskEvaluationSummary } from '../contracts/index'

export function verdictLabel(verdict: string): string {
  const labels: Record<string, string> = {
    passed: '通过', failed: '不通过', incomplete: '不完整',
    not_evaluated: '尚未测评',
  }
  return labels[verdict] ?? (verdict || '未知')
}

/** 总体结论徽标色：通过绿、不通过红、不完整/未测评黄。 */
export function verdictStatus(verdict: string): StatusKind {
  if (verdict === 'passed') return 'success'
  if (verdict === 'failed') return 'danger'
  return 'warning'
}

export function resultLabel(result: MetricResult): string {
  return result === 'passed' ? '通过' : result === 'failed' ? '不通过' : '无法判定'
}

export function resultStatus(result: MetricResult): StatusKind {
  return result === 'passed' ? 'success' : result === 'failed' ? 'danger' : 'warning'
}

export function dataStatusLabel(status: string): string {
  return status === 'complete' ? '完整' : status === 'incomplete' ? '不完整' : '缺失'
}

export function categoryLabel(category: string): string {
  const labels: Record<string, string> = {
    safety: '安全', trajectory: '轨迹', control: '控制', dynamics: '动力学',
    perception: '感知', localization: '定位', planning: '规划',
    execution: '执行', sensor: '传感器', system: '系统资源',
  }
  return labels[category] ?? category
}

/** 指标值展示：缺失为 —；比率类保留 4 位小数，其余 3 位。 */
export function metricValueText(value: number | null): string {
  if (value === null || value === undefined) return '—'
  return String(Math.round(value * 1000) / 1000)
}

/** 判定规则展示：eq/le/ge/绝对偏差。 */
export function ruleText(rule: string, threshold: number, unit: string): string {
  if (rule === 'eq') return `= ${threshold} ${unit}`
  if (rule === 'le') return `≤ ${threshold} ${unit}`
  if (rule === 'ge') return `≥ ${threshold} ${unit}`
  if (rule === 'abs_dev_le') return `与 1 的偏差 ≤ ${threshold}`
  return `${threshold} ${unit}`
}

export const useEvaluationStore = defineStore('evaluation', () => {
  const metrics = ref<MetricDefinition[]>([])
  const rules = ref<EvaluationRule[]>([])
  const evaluations = ref<Evaluation[]>([])
  const taskSummary = ref<TaskEvaluationSummary | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const selectedMetricId = ref<string | null>(null)
  const selectedRuleId = ref<string | null>(null)
  const selectedEvaluationId = ref<string | null>(null)
  const actingEvaluationId = ref<string | null>(null)

  const selectedMetric = computed(() =>
    metrics.value.find((m) => m.id === selectedMetricId.value) ?? null)
  const selectedRule = computed(() =>
    rules.value.find((r) => r.id === selectedRuleId.value) ?? null)
  const selectedEvaluation = computed(() =>
    evaluations.value.find((e) => e.id === selectedEvaluationId.value) ?? null)
  /** 最新规则（版本号最大者）；新建规则后自动取最新。 */
  const latestRule = computed(() => {
    let best: EvaluationRule | null = null
    let bestN = -1
    for (const rule of rules.value) {
      const n = Number(String(rule.version).replace(/^v/, '')) || 0
      if (n > bestN) { best = rule; bestN = n }
    }
    return best
  })

  function selectMetric(id: string | null): void { selectedMetricId.value = id }
  function selectRule(id: string | null): void { selectedRuleId.value = id }
  function selectEvaluation(id: string | null): void { selectedEvaluationId.value = id }

  async function loadMetrics(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listMetrics()
      metrics.value = res.metrics ?? []
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  async function createMetric(input: Parameters<typeof api.createMetric>[0]): Promise<MetricDefinition> {
    loading.value = true
    error.value = null
    try {
      const rec = await api.createMetric(input)
      metrics.value = [...metrics.value, rec]
      return rec
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  async function updateMetric(id: string, input: Parameters<typeof api.updateMetric>[1]): Promise<MetricDefinition> {
    loading.value = true
    error.value = null
    try {
      // 改阈值/公式即新版本：后端返回新版本记录，旧版保留。
      const rec = await api.updateMetric(id, input)
      metrics.value = metrics.value.map((m) => (m.id === id ? rec : m))
      return rec
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  async function loadRules(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listEvaluationRules()
      rules.value = res.evaluationRules ?? []
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  async function createRule(input: Parameters<typeof api.createEvaluationRule>[0]): Promise<EvaluationRule> {
    loading.value = true
    error.value = null
    try {
      const rec = await api.createEvaluationRule(input)
      rules.value = [rec, ...rules.value]
      return rec
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  let listRevision = 0
  async function loadEvaluations(params: { runId?: string; taskId?: string } = {}): Promise<void> {
    const revision = ++listRevision
    loading.value = true
    error.value = null
    try {
      const res = await api.listEvaluations(params)
      if (revision !== listRevision) return
      if (params.runId && res.evaluations.some(item => item.runId !== params.runId)) {
        throw new Error('测评报告与所选 Run 不一致')
      }
      evaluations.value = res.evaluations ?? []
    } catch (e) {
      if (revision !== listRevision) return
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      if (revision === listRevision) loading.value = false
    }
  }

  /** 手动测评/重评（终态 Run；重复测评新建记录，不覆盖旧记录）。 */
  async function evaluateRun(runId: string, input: Parameters<typeof api.evaluateRun>[1] = {}): Promise<Evaluation> {
    actingEvaluationId.value = runId
    error.value = null
    try {
      const rec = await api.evaluateRun(runId, input)
      evaluations.value = [rec, ...evaluations.value]
      selectedEvaluationId.value = rec.id
      return rec
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      actingEvaluationId.value = null
    }
  }

  async function loadTaskEvaluation(taskId: string): Promise<TaskEvaluationSummary> {
    loading.value = true
    error.value = null
    try {
      const res = await api.getTaskEvaluation(taskId)
      taskSummary.value = res
      return res
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  return {
    metrics, rules, evaluations, taskSummary, loading, error,
    selectedMetricId, selectedRuleId, selectedEvaluationId, actingEvaluationId,
    selectedMetric, selectedRule, selectedEvaluation, latestRule,
    selectMetric, selectRule, selectEvaluation,
    loadMetrics, createMetric, updateMetric,
    loadRules, createRule, loadEvaluations, evaluateRun, loadTaskEvaluation,
  }
})

export type { EvaluationVerdict }
