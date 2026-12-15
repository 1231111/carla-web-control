import type { SensorFault } from '../../dashboard/models/sensorFault'

interface FaultSample {
  frame: number
  sensorId: number
  bytes: number
  sha256: string
}

export interface SensorFaultReceipt {
  planSha256: string
  kind: SensorFault['kind']
  effect: SensorFault['effect']
  step: number
  original: FaultSample
  injected: FaultSample | null
  source?: FaultSample
  actualDelayMs?: number
}

export interface SensorFaultCoverage {
  status: 'verified' | 'partial' | 'not-reached' | 'no-effect' | 'unverified'
  plan: SensorFault
  planSha256: string
  scheduledSteps: number
  reachedSteps: number | null
  observedSteps: number
  missingSteps: number | null
  changedSteps: number
  unchangedSteps: number
  interceptedSteps: number
  deliveredSteps: number
  safeStopSteps: number
  evidenceSha256: string | null
}
