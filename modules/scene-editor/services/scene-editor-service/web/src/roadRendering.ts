import { meshStrip, type XY } from './roads'

/** Split by physical arc length. A two-point straight must still have real gaps. */
export function brokenMarking(edge: XY[], inner: XY[], dashM = 3, gapM = 3): Float32Array {
  if (edge.length !== inner.length || dashM <= 0 || gapM <= 0) throw new Error('标线参数无效')
  let station = 0
  const triangles: number[] = [], period = dashM + gapM
  const mix = (a: XY, b: XY, t: number): XY => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
  for (let i = 0; i < edge.length - 1; i++) {
    const a = edge[i]!, b = edge[i + 1]!, c = inner[i]!, d = inner[i + 1]!
    const length = Math.hypot(b[0] - a[0], b[1] - a[1])
    if (!Number.isFinite(length)) throw new Error('标线坐标无效')
    let local = 0
    while (local < length - 1e-9) {
      const phase = (station + local) % period, visible = phase < dashM
      const boundary = visible ? dashM - phase : period - phase
      const end = Math.min(length, local + Math.max(boundary, 1e-8))
      if (visible) triangles.push(...meshStrip([mix(a, b, local / length), mix(a, b, end / length)],
        [mix(c, d, local / length), mix(c, d, end / length)], .025))
      local = end
    }
    station += length
  }
  return new Float32Array(triangles)
}
