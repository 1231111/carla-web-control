export function detectionSource(result: any): string | null
export function retainedImageSource(previous: any, result: any, options?: any): string | null
export function imageWorldScope(world: any): string | null
export function hasPairedImageResult(result: any): boolean
export function pairedDetectionHeader(header: any, requested: any, receivedAt: number): any
export function frameStillDrawable(value: any, now: number): boolean
export class LatestDetectionFrameLoader {
  constructor(options: any)
  source: string | null
  displayed: any
  inFlight: any
  pending: any
  setScope(value: any): void
  setSource(value: any): void
  pause(): void
  clearDisplay(): void
  expire(): boolean
  submit(value: any): void
  stop(): void
}
