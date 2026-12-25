import type { AlgorithmWalStatus, RunRecord } from '../../simulation/contracts/index'

const stepBudgetMs = 50
const positive = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value > 0

// WAL counters span the entire Run, while samples cover only the current batch.
function validWal(wal: AlgorithmWalStatus | undefined, completed: number): wal is AlgorithmWalStatus {
  return !!wal && [wal.accepted, wal.synced, wal.pending, wal.peakPending, wal.capacity, wal.syncBatches]
    .every(count => Number.isSafeInteger(count) && count >= 0)
    && wal.accepted >= completed && wal.synced + wal.pending === wal.accepted
    && wal.capacity > 0 && wal.pending <= wal.peakPending && wal.peakPending <= wal.capacity
    && typeof wal.failed === 'boolean' && typeof wal.published === 'boolean'
    && (!wal.published || (!wal.failed && wal.pending === 0 && wal.syncBatches > 0))
}

/** Only the management service's measured batch, including its final stop. */
export function algorithmLoopTiming(run: RunRecord | null) {
  const loop = run?.algorithmLoop
  if (!loop) return null
  const { completedSteps, maxSteps, stepP95Ms, totalWallMs } = loop
  const realtime = loop.archiveMode === 'realtime-wal'
  const wal = realtime && validWal(loop.wal, completedSteps) ? loop.wal : null
  const stepWallMs = realtime ? loop.walStepWallMs : loop.stepWallMs
  const modeConsistent = realtime ? loop.stepWallMs?.length === 0
    : (loop.archiveMode === undefined || loop.archiveMode === 'strict') && !loop.wal && !loop.walStepWallMs?.length
  const validCounts = Number.isInteger(maxSteps) && maxSteps > 0 && maxSteps <= 240
    && Number.isInteger(completedSteps) && completedSteps > 0 && completedSteps <= maxSteps
  const samples = validCounts && Array.isArray(stepWallMs) && stepWallMs.length === completedSteps
    && Array.from(stepWallMs).every(positive) ? stepWallMs : null
  const misses = samples?.filter(ms => ms > stepBudgetMs).length ?? null
  const sorted = samples && [...samples].sort((a, b) => a - b)
  const maximum = sorted ? sorted[completedSteps - 1] : null
  const p99 = sorted ? sorted[Math.ceil(completedSteps * .99) - 1] : null
  const sum = samples?.reduce((total, ms) => total + ms, 0)
  const mean = positive(sum) ? Number((sum / completedSteps).toFixed(3)) : null
  const p95 = positive(stepP95Ms) ? stepP95Ms : null
  const stopped = loop.state === 'stopped' && run.state === 'STOPPED' && !run.gatewayOutcomeUnknown
    && !run.gatewayExecution?.pending
  // The server rounds every duration independently to 0.001 ms.
  const durationValid = positive(sum) && positive(totalWallMs)
    && sum <= totalWallMs + (completedSteps + 1) * .0005
  const throughput = stopped && durationValid ? completedSteps * 1000 / totalWallMs : null
  const consistent = modeConsistent && sorted && sorted[Math.ceil(completedSteps * .95) - 1] === p95
  const decision = run.lastSensorAlgorithmDecision
  const fault = !!loop.lastError || !!loop.checkpointFailures || run.collisionStopRequired
    || decision?.state === 'safe-stop' || decision?.state === 'invalid-evidence'
  const confirmed = decision?.state === 'applied' && Number.isSafeInteger(decision.inputFrame)
    && decision.inputFrame !== null && decision.inputFrame >= 0 && Number.isSafeInteger(decision.outputFrame)
    && decision.outputFrame === decision.inputFrame + 1
  let summary = '本批尚未结束'
  if (realtime && loop.wal?.failed) summary = '预写日志故障'
  else if (fault) summary = '本批发生故障'
  else if (misses) summary = '存在超期步骤'
  else if (!['running', 'starting', 'stopping'].includes(loop.state)) {
    if (!stopped || completedSteps !== maxSteps) summary = '本批未完整执行'
    else if (!consistent || !confirmed || (realtime && !wal) || loop.checkpointFailures !== 0 || loop.lastError !== null
      || !positive(throughput)) summary = '证据不足，无法判定'
    else if (throughput < 20) summary = '含收尾吞吐低于 20 Hz'
    else if (realtime) summary = wal?.published ? '本批预写确认无超期，回放已发布' : '回放未发布，无法判定'
    else summary = '本批无超期且吞吐达到 20 Hz'
  }
  const rate = positive(throughput) ? throughput.toFixed(2) : null
  return { realtime, wal, mean, p95, p99, maximum, misses, summary,
    rate: rate === '20.00' && throughput !== null && throughput < 20 ? '< 20.00' : rate }
}
