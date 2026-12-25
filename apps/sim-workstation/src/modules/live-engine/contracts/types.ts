

export type CarlaVersionFamily = '0.9' | '1.0'

export interface CarlaVersionStatus {
  versions: { version: CarlaVersionFamily; installed: boolean }[]
  selectedVersion: CarlaVersionFamily
  runningVersion: string | null
  operation: {
    state: 'idle' | 'switching' | 'succeeded' | 'failed'
    targetVersion: CarlaVersionFamily | null
    message: string
  } | null
}

export type GatewayRunAction = 'start' | 'pause' | 'resume' | 'step' | 'stop'
