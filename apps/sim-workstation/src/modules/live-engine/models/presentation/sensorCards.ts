import { finiteNumber, formatCount, formatNumber, formatVector, proximityReadings, sensorTiming, validatedHistogram } from './telemetry.mjs'
import { displayEngineText } from './displayEngineText.mjs'
import { UPDATE_DELAY_EXPLANATION } from './updateDelay.mjs'

export const SENSOR_TITLES = [
  ['lidar', 'LiDAR', '激光雷达', '◉'], ['camera', 'Camera', '摄像头', '▣'], ['radar', 'Radar', '毫米波雷达', '◌'],
  ['gnss', 'GNSS', '卫星定位', '⌖'], ['imu', 'IMU', '惯性测量', '∿'], ['ultrasonic', 'Ultrasonic', '超声近似', '≋']
] as const
export interface CardRow { label: string; value: string }

export function sensorCardRows(sensor: any, detection: any): CardRow[] {
  if (!sensor?.displayAvailable) return []
  const { key, values: v, config: c, measuredHz } = sensor
  const row = (label: string, value: string) => ({ label, value })
  if (key === 'lidar') return [row('点数', formatCount(v.point_count)),
    row('线数 / 实测频率', `${formatCount(c.channels)} 线 · ${formatNumber(measuredHz, 1)} Hz`),
    row('量程 / 转频', `${formatNumber(c.range_m, 0)} m · ${formatNumber(c.rotation_hz, 1)} Hz`)]
  if (key === 'camera') {
    const fps = (value: unknown, digits = 1) => {
      const hz = finiteNumber(value)
      return hz !== null && hz >= 0 ? `${formatNumber(hz, digits)} FPS` : '—'
    }
    const target = sensorTiming(key, c).configuredHz
    return [row('图像尺寸', `${formatCount(v.width)} × ${formatCount(v.height)}`),
      row('采集目标', fps(target, Number.isInteger(target) ? 0 : 1)),
      row('实测采集', fps(measuredHz)), row('实测推理', fps(detection?.measuredHz)),
      row('目标数 / 耗时', `${formatCount(detection?.count)} · ${formatNumber(detection?.inferenceMs, 0)} ms`)]
  }
  if (key === 'radar') return [row('雷达回波', formatCount(v.detection_count)),
    ...(Array.isArray(v.returns) ? v.returns.filter((item: any) => item && typeof item === 'object').slice(0, 2)
      .map((item: any, index: number) => row(`R${index + 1} 距离 / 速度`, `${formatNumber(item.depth_m, 1)} m · ${formatNumber(item.velocity_mps, 1)} m/s`)) : []),
    row('实测频率', `${formatNumber(measuredHz, 1)} Hz`)]
  if (key === 'gnss') return [row('经度', `${formatNumber(v.longitude_deg, 6)} °`),
    row('纬度', `${formatNumber(v.latitude_deg, 6)} °`), row('海拔', `${formatNumber(v.altitude_m, 2)} m`),
    row('实测频率', `${formatNumber(measuredHz, 1)} Hz`)]
  if (key === 'imu') {
    const compass = finiteNumber(v.compass_rad)
    return [row('加速度 · m/s²', formatVector(v.accelerometer_mps2)), row('角速度 · rad/s', formatVector(v.gyroscope_radps)),
      row('罗盘航向', `${formatNumber(compass === null ? null : compass * 180 / Math.PI, 1)} °`)]
  }
  if (key === 'ultrasonic') return [row('扫描 / 耗时', `${formatNumber(measuredHz, 1)} Hz · ${formatNumber(v.scan_duration_ms, 0)} ms`)]
  return []
}

export function buildSensorCard(sensor: any, detection: any, delay: any, currentMap: string) {
  const meta = SENSOR_TITLES.find(value => value[0] === sensor.key)!
  const details = displayEngineText([
    `来源：${sensor.source ?? '—'}；展示来源：${sensor.displaySource ?? '—'}`,
    `原始状态：${sensor.label}${sensor.displayRetained ? '；保留末次真实测量' : ''}`,
    UPDATE_DELAY_EXPLANATION,
    `传感器：${formatCount(sensor.sensorId)}；父实体：${formatCount(sensor.parentId)}`,
    `测量帧：${formatCount(sensor.frame)}；展示帧：${formatCount(sensor.displayFrame)}`,
    `仿真时间：${formatNumber(sensor.displayMeasurementTime, 3)} s；后端接收年龄：${formatNumber(sensor.ageMs, 0)} ms`,
    `延迟门槛：${formatNumber(sensor.timing.delayedAfterMs, 0)} ms；停更门槛：${formatNumber(sensor.timing.staleAfterMs, 0)} ms`,
    sensor.message
  ].filter(Boolean).join('\n'))
  let note = ''
  if (sensor.displayAvailable && sensor.key === 'gnss') note = '仿真定位 · 地图地理参考'
  if (sensor.displayAvailable && sensor.key === 'ultrasonic') note = '几何射线测距 · 非声学物理模型'
  if (sensor.displayAvailable && sensor.key === 'radar' && sensor.values.detection_count === 0) note = '当前帧无雷达回波'
  if (sensor.displayAvailable && sensor.key === 'camera' && detection?.displayAvailable) note = detection.count === 0 ? '本帧未检出目标' : '真实模型输出 · 同帧框在主画面展示'
  return {
    key: meta[0], title: meta[1], subtitle: meta[2], icon: meta[3], details,
    available: sensor.displayAvailable, rows: sensorCardRows(sensor, detection),
    delay: delay?.text ?? '--', delayMs: delay?.ageMs ?? '', note,
    emptyTitle: sensor.status === 'disabled' ? '传感器未启用' : sensor.status === 'fault' ? '数据不可用' : '等待测量数据',
    emptyMessage: sensor.status === 'disabled' ? '启用后显示真实测量' : sensor.status === 'fault' ? '悬停查看故障详情' : '尚无当前来源的测量',
    histogram: sensor.key === 'lidar' && sensor.displayAvailable ? validatedHistogram(sensor.values.histogram) : null,
    proximity: sensor.key === 'ultrasonic' && sensor.displayAvailable && sensor.displaySource === 'CARLA 几何射线' ? proximityReadings(sensor) : [],
    noteTitle: sensor.key === 'gnss' ? `当前地图 ${currentMap || '未提供'}：经纬度来自地图 OpenDRIVE 地理参考；原点可为 0°/0°，并非物理 GPS 实测。` : note
  }
}
