export const SENSOR_KEYS: readonly string[]
export const STALE_AFTER_MS: number
export const STATUS_LABELS: Record<string, string>
export function hasTelemetrySnapshot(value: any): boolean
export function finiteNumber(value: any): number | null
export function formatNumber(value: any, digits?: number): string
export function formatCount(value: any): string
export function formatVector(value: any, digits?: number): string
export function formatAge(value: any): string
export function sensorTiming(key: string, config: any): any
export function validatedHistogram(value: any): { min: number; max: number; bins: number[] } | null
export function normalizeTelemetry(value: any, options?: any): Record<string, any>
export function proximityReadings(value: any): { position: string; label: string; status: string }[]
export function normalizeEvents(value: any, limit?: number): any[]
