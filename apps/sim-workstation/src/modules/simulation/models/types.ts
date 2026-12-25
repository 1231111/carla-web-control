/**
 * src/modules/simulation/models/types.ts — P03 仿真模块：类型。
 * 场景编辑态（保存流程用；完整 SceneSnapshot 是 P05 的事）。
 */
import type { RunState } from '../contracts/index'

export type { RunState }

/** 场景编辑态：名称 + 地图 + 环境 + 交通配置（P03 保存快照的全部内容）。 */
export interface SceneEditState {
  name: string
  mapId: string
  // P10：雨/雾/雪/道路状态/时刻/光照为可选（旧编辑态只有 weather/friction/timeOfDay）。
  environment: {
    weather: string
    friction: number
    timeOfDay: string
    rain?: number
    fog?: number
    snow?: number
    roadState?: string
    clockTime?: string | null
    lighting?: string | null
  }
  traffic: { npcCount: number; seed: number; timeScale: number }
}

/** 运行时日志条目（底部“日志”页签的数据源；只记真实事件，不造日志）。 */
export interface RuntimeLogEntry {
  time: string // ISO 时间戳
  level: 'info' | 'warn' | 'error'
  message: string
}

/** 实时曲线采样点（底部“实时曲线”页签；环形缓存，见 BottomPanel）。 */
export interface CurvePoint {
  t: number // 仿真时间（秒）
  speed: number // m/s
  steer: number // rad
  accel: number // m/s²（P14 新增，与 EgoState.accel 同源）
}
