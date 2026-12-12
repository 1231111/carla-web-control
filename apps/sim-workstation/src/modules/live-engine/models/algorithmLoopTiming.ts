import type { RunRecord } from '../../../api'

const stepBudgetMs = 50
const positive = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value > 0

/** Only the management service's measured batch, including its final stop. */
export function algorithmLoopTiming(run: RunRecord | null) {
  const loop = run?.algorithmLoop
  if (!loop) return null
  const { completedSteps, maxSteps, stepWallMs, stepP95Ms, totalWallMs } = loop
  const validCounts = Number.isInteger(maxSteps) && maxSteps > 0 && maxSteps <= 240
    && Number.isInteger(completedSteps) && completedSteps > 0 && completedSteps <= maxSteps
  const samples = validCounts && Array.isArray(stepWallMs) && stepWallMs.length === completedSteps
    && Array.from(stepWallMs).every(positive) ? stepWallMs : null
  const misses = samples?.filter(ms => ms > stepBudgetMs).length ?? null
  const maximum = samples ? Math.max(...samples) : null
  const p95 = positive(stepP95Ms) ? stepP95Ms : null
  const stopped = loop.state === 'stopped' && run.state === 'STOPPED' && !run.gatewayOutcomeUnknown
    && !run.gatewayExecution?.pending
  // The server rounds every duration independently to 0.001 ms.
  const durationValid = samples && positive(totalWallMs)
    && samples.reduce((sum, ms) => sum + ms, 0) <= totalWallMs + (completedSteps + 1) * .0005
  const throughput = stopped && durationValid ? completedSteps * 1000 / totalWallMs : null
  const consistent = samples && [...samples].sort((a, b) => a - b)[Math.ceil(completedSteps * .95) - 1] === p95
  const decision = run.lastSensorAlgorithmDecision
  const fault = !!loop.lastError || !!loop.checkpointFailures || run.collisionStopRequired
    || decision?.state === 'safe-stop' || decision?.state === 'invalid-evidence'
  const confirmed = decision?.state === 'applied' && Number.isSafeInteger(decision.inputFrame)
    && decision.inputFrame !== null && decision.inputFrame >= 0 && Number.isSafeInteger(decision.outputFrame)
    && decision.outputFrame === decision.inputFrame + 1
  let summary = '本批尚未结束'
  if (fault) summary = '本批发生故障'
  else if (misses) summary = '存在超期步骤'
  else if (!['running', 'starting', 'stopping'].includes(loop.state)) {
    if (!stopped || completedSteps !== maxSteps) summary = '本批未完整执行'
    else if (!consistent || !confirmed || loop.checkpointFailures !== 0 || loop.lastError !== null
      || !positive(throughput)) summary = '证据不足，无法判定'
    else summary = throughput < 20 ? '含收尾吞吐低于 20 Hz' : '本批无超期且吞吐达到 20 Hz'
  }
  const rate = positive(throughput) ? throughput.toFixed(2) : null
  return { p95, maximum, misses, summary,
    rate: rate === '20.00' && throughput !== null && throughput < 20 ? '< 20.00' : rate }
}
