export const MAX_POINTS: number
export const STALE_AFTER_MS: number
export const SENSOR_HEIGHT: number
export const GROUND_LEVEL: number
export const CONTOUR_BAND: number
export const CONTOUR_SPAN: number
export interface SweepReport { complete: boolean; slices: number; covered_bins: number | null; bins: number }
export interface NormalizedFrame {
  points: number[][]
  intensities: (number | null)[]
  ego: any
  measurementPose: any
  frame: number
  updatedAt: number
  age?: number | null
  timestamp: number
  height: number
  mount: any
  hasIntensity: boolean
  sweepComplete: boolean
  sweep: SweepReport | null
}
export interface CloudData { positions: Float32Array; colors: Float32Array; emphasis: Float32Array; count: number; hasIntensity: boolean }
export function buildEmphasis(positions: Float32Array, count: number): Float32Array
export function normalizeFrame(data: any): NormalizedFrame | null
export function appendFrame(history: NormalizedFrame[], frame: NormalizedFrame): NormalizedFrame[]
export function buildCloud(history: NormalizedFrame[], mode?: string, range?: number, targetEgo?: any): CloudData
export function sourceMismatch(data: any): boolean
export function poseOf(ego: any): { p: any; m: number[] } | null
export function sampleColor(value: number): number[]
export function localPointToWorld(point: number[], transform: any): number[] | null
export function reprojectPoint(point: number[], sourceEgo: any, targetEgo: any, height?: number): number[]
