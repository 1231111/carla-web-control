export interface StandardEnvironment {
  schemaVersion: 'aw-hil.standard-environment-definition/1'; dateTime: string; animation: boolean
  cloudState: 'skyOff' | 'free' | 'cloudy' | 'overcast' | 'rainy'
  sun: { intensityLux: number; azimuthRad: number; elevationRad: number }
  fogVisualRangeM: number; precipitation: { type: 'dry' | 'rain' | 'snow'; intensity: number }
  source: { kind: 'design' | 'measured'; reference: string; sourceSha256?: string | null }
}
const object = (v: unknown): v is Record<string, any> => !!v && typeof v === 'object' && !Array.isArray(v)
const finite = (v: unknown, min: number, max: number) => typeof v === 'number' && Number.isFinite(v) && v >= min && v <= max
const exact = (v: Record<string, unknown>, keys: string[]) => Object.keys(v).every(k => keys.includes(k))
function requireValue(value: unknown, message: string): asserts value { if (!value) throw new Error(message) }
export function validateStandardEnvironment(value: unknown): StandardEnvironment {
  requireValue(object(value) && exact(value, ['schemaVersion','dateTime','animation','cloudState','sun','fogVisualRangeM','precipitation','source']), '标准环境字段无效')
  requireValue(value.schemaVersion === 'aw-hil.standard-environment-definition/1', '标准环境版本不受支持')
  requireValue(typeof value.dateTime === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(value.dateTime), '请填写标准环境日期时间（精确到秒）')
  const date = new Date(value.dateTime + 'Z')
  requireValue(Number.isFinite(date.getTime()) && date.toISOString().slice(0, 19) === value.dateTime && !value.dateTime.startsWith('0000'), '标准环境日期不存在')
  requireValue(typeof value.animation === 'boolean' && ['skyOff','free','cloudy','overcast','rainy'].includes(value.cloudState), '请选择时间推进与标准云况')
  const sun = value.sun
  requireValue(object(sun) && exact(sun, ['intensityLux','azimuthRad','elevationRad']) && finite(sun.intensityLux, 0, 1e9) && finite(sun.azimuthRad, 0, 2 * Math.PI) && finite(sun.elevationRad, -Math.PI / 2, Math.PI / 2), '请填写有来源的太阳照度与弧度角度')
  requireValue(finite(value.fogVisualRangeM, Number.MIN_VALUE, 1e9), '可视距离须大于零（米）')
  const precipitation = value.precipitation
  requireValue(object(precipitation) && exact(precipitation, ['type','intensity']) && ['dry','rain','snow'].includes(precipitation.type) && finite(precipitation.intensity, 0, 1) && (precipitation.type === 'dry') === (precipitation.intensity === 0), '无降水强度须为零，雨雪强度须大于零且不超过 1')
  const source = value.source
  requireValue(object(source) && exact(source, ['kind','reference','sourceSha256']) && ['design','measured'].includes(source.kind) && typeof source.reference === 'string' && !!source.reference.trim() && source.reference.length <= 256, '请填写标准环境设计或测量来源')
  requireValue(source.sourceSha256 == null || typeof source.sourceSha256 === 'string' && /^[a-f0-9]{64}$/.test(source.sourceSha256), '标准环境来源摘要无效')
  return JSON.parse(JSON.stringify(value))
}
export function validateEnvironmentConsistency(environment: Record<string, any>) {
  if (environment.standardDefinition == null) return
  const standard = validateStandardEnvironment(environment.standardDefinition)
  requireValue(environment.weather !== 'dust', '扬尘尚无标准导出映射')
  requireValue(environment.clockTime == null || environment.clockTime === standard.dateTime.slice(11,16), '场景时刻与标准环境不一致')
  const clouds: Record<string, string> = { clear: 'free', cloudy: 'cloudy', rain: 'rainy' }
  requireValue(!clouds[environment.weather] || standard.cloudState === clouds[environment.weather], '天气与标准云况不一致')
  if (['rain','snow'].includes(environment.weather)) requireValue(standard.precipitation.type === environment.weather && typeof environment[environment.weather] === 'number' && Math.abs(environment[environment.weather] - standard.precipitation.intensity) <= 1e-12, '雨雪天气与标准降水强度不一致')
  else requireValue(standard.precipitation.type === 'dry', '非雨雪天气须为无降水')
  for (const key of ['rain','snow']) requireValue(environment[key] == null || environment[key] === 0 || environment.weather === key, '雨雪比例与天气不一致')
}
