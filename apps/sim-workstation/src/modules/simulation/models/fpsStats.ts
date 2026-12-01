/**
 * src/modules/simulation/models/fpsStats.ts — P04 FPS 统计（纯函数模型）。
 *
 * 滑动窗口（最近 120 帧）帧间隔统计：均值 FPS 与最低 FPS（窗口内最慢
 * 单帧换算）。只做统计，不做任何降质决策；低于阈值时由调用方记录/提示。
 */
export class FpsStats {
  private readonly capacity = 120
  private dts: number[] = []
  private lastNow: number | null = null

  /** 喂一帧的时间戳（performance.now() 毫秒）。dt<=0 或 >5s 的异常间隔丢弃。 */
  addFrame(nowMs: number): void {
    if (this.lastNow !== null) {
      const dt = nowMs - this.lastNow
      if (dt > 0 && dt < 5000) {
        this.dts.push(dt)
        if (this.dts.length > this.capacity) this.dts.shift()
      }
    }
    this.lastNow = nowMs
  }

  /** 直接喂帧间隔（毫秒），供测试与非 rAF 调用方使用。 */
  addSample(dtMs: number): void {
    if (dtMs > 0 && dtMs < 5000) {
      this.dts.push(dtMs)
      if (this.dts.length > this.capacity) this.dts.shift()
    }
  }

  get samples(): number {
    return this.dts.length
  }

  /** 窗口均值 FPS；无采样时为 0。 */
  get avg(): number {
    if (this.dts.length === 0) return 0
    const mean = this.dts.reduce((a, b) => a + b, 0) / this.dts.length
    return Math.round(1000 / mean)
  }

  /** 窗口最低 FPS（最慢单帧换算）；无采样时为 0。 */
  get min(): number {
    if (this.dts.length === 0) return 0
    return Math.round(1000 / Math.max(...this.dts))
  }

  reset(): void {
    this.dts = []
    this.lastNow = null
  }
}
