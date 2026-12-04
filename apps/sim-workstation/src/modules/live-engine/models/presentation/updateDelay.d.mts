export const UPDATE_DELAY_EXPLANATION: string
export const DELAY_DISPLAY_INTERVAL_MS: number
export function formatUpdateDelay(value: any): string
export class UpdateDelaySampler { update(telemetry: any, options?: any): Record<string, { ageMs: number | null; text: string; sampledAtMs?: number }> }
