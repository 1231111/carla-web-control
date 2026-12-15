/** Derived from one CARLA ActorSnapshot in the vehicle's X-forward, Y-right plane. */
interface ActorVelocityReference {
  referencePoint: 'carla-actor-origin-estimate'
  minimumAbsLongitudinalMps: number
  centerOfMassSideslipDeg: null
  centerOfMassMissingReason: 'actor-velocity-reference-unverified'
}

export interface BodyVelocityAngle extends ActorVelocityReference {
  frame: number | null
  simulationTime: number | null
  status: 'forward' | 'reverse' | 'stationary' | 'low-longitudinal' | 'missing' | 'invalid'
  longitudinalMps: number | null
  lateralMps: number | null
  angleDeg: number | null
}

export interface BodyVelocitySummary extends ActorVelocityReference {
  status: 'available' | 'partial' | 'unavailable'
  expectedFrames: number | null
  forwardFrames: number
  reverseFrames: number
  stationaryFrames: number
  lowLongitudinalFrames: number
  missingFrames: number | null
  invalidFrames: number
  peakAbsDeg: number | null
  peakFrame: number | null
  rmsDeg: number | null
}

export const centerOfMassNote = '质心侧偏角缺测，尚未证实 CARLA 速度取点位于车辆质心。'

export function angleText(value: number | null): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(3) + '°' : '—'
}
