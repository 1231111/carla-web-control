import type { DynamicsEvidenceInput, DynamicsReport, MassReceipts } from '../../resource-library/nativeMass'
import type { EvaluationMetricResult, EvaluationVerdict } from '../../evaluation/contracts/index'
export type BrakeSample = {
  frame: number
  t: number
  phase: 'accelerate' | 'stabilize' | 'brake' | 'stopped'
  speedKmh: number
  accel: number
  brake: number
  distance: number
}

export const metrics = [
  { key: 'brakeDistanceM', label: '制动距离', unit: 'm' },
  { key: 'brakeTimeS', label: '制动时间', unit: 's' },
  { key: 'triggerSpeedKmh', label: '触发车速', unit: 'km/h' },
  { key: 'peakDecelMps2', label: '峰值减速度', unit: 'm/s²' },
] as const
type Measurements = Record<typeof metrics[number]['key'], number>
type Readback = { readback: Record<string, unknown> & { massKg?: number } }
type Comparison = { baselineRunId: string } & (
  | { comparable: false; reason: string }
  | { comparable: true; baseline: Measurements & Readback; delta: Measurements }
)
type Complete = Measurements & Readback & {
  status: 'completed'
  reason: null
  engine: string
  conditions: string
  frames: number
  triggerFrame: number
  stopFrame: number
}
export type BrakeReportData = {
  runId: string | null
  dynamicsEvidence?: DynamicsEvidenceInput
  dynamicsReport?: DynamicsReport
  dynamicsReceipts?: MassReceipts
  productionAccepted: false
  accuracy: 'missing-independent-reference'
  controller: 'carla-emergency-stop/v1'
  generalAssessment?: {
    applicability: 'reference-only'
    verdict: Exclude<EvaluationVerdict, 'not_evaluated'>
    ruleVersion: string
    violations: Pick<EvaluationMetricResult, 'metricId' | 'name' | 'value' | 'unit' | 'rule' | 'threshold'>[]
  }
  comparison?: Comparison
  curve: BrakeSample[]
} & (Complete | { status: 'incomplete' | 'failed' | 'cancelled'; reason: string })

export const brakeStatusLabel: Record<BrakeReportData['status'], string> = {
  completed: '制动专项完成', cancelled: '制动专项已中止', failed: '制动专项失败', incomplete: '制动专项证据不足',
}

export const retestLink = (runId: string) => ({
  path: '/', query: { baselineRunId: runId }, hash: '#brake-trial',
})
export const replayLink = (runId: string) => ({ path: '/', query: { panel: 'replay', runId } })
export const reportLink = (runId: string) => ({ path: '/reports', query: { runId } })

export function completeReport(report: BrakeReportData) {
  if (report.status !== 'completed' || !report.runId || report.productionAccepted !== false
      || !Array.isArray(report.curve) || report.frames !== report.curve.length || report.frames > 240
      || !metrics.every(m => Number.isFinite(report[m.key]))) return null
  const points = report.curve
  if (!points.length || !points.every((p, i) => p && Number.isSafeInteger(p.frame)
      && p.frame === points[0].frame + i && Math.abs(p.t - i * .05) < 1e-6
      && [p.t, p.speedKmh, p.accel, p.brake, p.distance].every(Number.isFinite)
      && ['accelerate', 'stabilize', 'brake', 'stopped'].includes(p.phase))) return null
  const trigger = points.findIndex(p => p.frame === report.triggerFrame)
  const stop = points.findIndex(p => p.frame === report.stopFrame)
  if (trigger < 0 || stop <= trigger || points[trigger].phase !== 'brake'
      || points[points.length - 1].phase !== 'stopped') return null
  return { ...report, runId: report.runId, trigger, stop }
}

export const series = {
  speedKmh: { name: '车速', unit: 'km/h', color: 'var(--aw-color-info)' },
  accel: { name: '纵向加速度', unit: 'm/s²', color: 'var(--aw-color-success)' },
  brake: { name: '制动控制回读', unit: '%', color: 'var(--aw-color-danger)' },
  distance: { name: '制动距离', unit: 'm', color: 'var(--aw-color-warning)' },
}
export type CurveKey = keyof typeof series

/** Keep the native time origin. Braking distance is only defined from trigger to stop. */
export function chart(report: NonNullable<ReturnType<typeof completeReport>>, key: CurveKey) {
  const { trigger, stop, curve } = report
  const start = key === 'distance' ? trigger : 0
  const end = key === 'distance' ? stop : curve.length - 1
  const subset = curve.slice(start, end + 1)
  const values = subset.map(p => key === 'distance' ? p.distance - curve[trigger].distance
    : key === 'brake' ? 100 * p.brake : p[key])
  const xmin = curve[start].t, xmax = curve[end].t
  const ymin = Math.floor(Math.min(0, ...values)), ymax = Math.ceil(Math.max(0, ...values))
  const x = (t: number) => 50 + 500 * (t - xmin) / (xmax - xmin)
  const y = (n: number) => 142 - 126 * (n - ymin) / (ymax - ymin || 1)
  const points = subset.map((p, i) => ({ ...p, x: x(p.t), y: y(values[i]), value: values[i] }))
  return {
    ...series[key], points, path: points.map(p => p.x.toFixed(2) + ',' + p.y.toFixed(2)).join(' '),
    ticks: [...new Set([ymin, 0, ymax])].map(value => ({ value, y: y(value) })),
    triggerX: x(curve[trigger].t), stopX: x(curve[stop].t), start, end, xmin, xmax,
  }
}

export function curveCsv(curve: BrakeSample[]) {
  return ['frame,time_s,speed_kmh,longitudinal_acceleration_mps2,brake_control,cumulative_distance_m',
    ...curve.map(p => [p.frame, p.t, p.speedKmh, p.accel, p.brake, p.distance].join(','))].join('\r\n')
}
