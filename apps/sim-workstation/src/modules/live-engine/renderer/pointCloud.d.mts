export const MAX_POINTS: number
export const STALE_AFTER_MS: number
export const SENSOR_HEIGHT: number
export interface NormalizedFrame {
  points: number[][]
  intensities: (number | null)[]
  ego: any
  measurementPose: any
  frame: number
  updatedAt: number
  timestamp: number
  height: number
  mount: any
  hasIntensity: boolean
}
export interface CloudData { positions: Float32Array; colors: Float32Array; count: number; hasIntensity: boolean }
export function normalizeFrame(data: any): NormalizedFrame | null
export function appendFrame(history: NormalizedFrame[], frame: NormalizedFrame): NormalizedFrame[]
export function buildCloud(history: NormalizedFrame[], mode?: string, range?: number, targetEgo?: any): CloudData
export function sourceMismatch(data: any): boolean
export function poseOf(ego: any): { p: any; m: number[] } | null
export function sampleColor(value: number): number[]
export function localPointToWorld(point: number[], transform: any): number[] | null
export function reprojectPoint(point: number[], sourceEgo: any, targetEgo: any, height?: number): number[]
