export const DETECTION_LABELS: Record<string, string>
export function normalizeDetection(value: any, options?: any): any
export function previewGeometryMatches(value: any, width: number, height: number): boolean
export function coverBox(bbox: number[], imageWidth: number, imageHeight: number, viewportWidth: number, viewportHeight: number): { left: number; top: number; width: number; height: number } | null
export function canDrawDetectionFrame(value: any, frame: any, camera: any, parent: any): boolean
