<script lang="ts">
import type { SceneEnvironment, SceneOpenScenarioEnvironment } from './sceneDocument'

/** Empty numbers exist only in this local form, never in a saved scene. */
export interface SceneEnvironmentDraft extends Omit<Partial<SceneEnvironment>, 'openScenario' | 'nativeWeather'> {
  openScenario?: {
    source: string; dateTime: string; cloudState: SceneOpenScenarioEnvironment['cloudState'] | ''
    sun: { azimuthRad: number | null; elevationRad: number | null; intensity: number | null }
    fogVisualRangeM: number | null; roadFrictionScaleFactor: number | null
  }
  nativeWeather?: {
    source: string; targetCarlaVersion: '1.0' | '0.9.16' | ''
    parameters: Record<string, number | null>
  }
}

export const nativeWeatherFields = [
  { key: 'precipitation', label: '原生降水强度（%）', required: true, min: 0, max: 100 },
  { key: 'fog_density', label: '原生雾密度（%）', required: true, min: 0, max: 100 },
  { key: 'sun_altitude_angle', label: '原生太阳高度角（度）', required: true, min: -90, max: 90 },
  { key: 'sun_azimuth_angle', label: '原生太阳方位角（度）', required: true, min: 0, max: 360 },
  { key: 'wetness', label: '原生湿润程度（%）', required: true, min: 0, max: 100 },
  { key: 'cloudiness', label: '原生云量（%）', required: true, min: 0, max: 100 },
  { key: 'wind_intensity', label: '原生风力强度（%）', required: true, min: 0, max: 100 },
  { key: 'precipitation_deposits', label: '原生地面积水（%）', required: false, min: 0, max: 100 },
  { key: 'fog_distance', label: '原生雾起始距离（米）', required: false, min: 0, max: 1_000_000 },
  { key: 'fog_falloff', label: '原生雾高度衰减', required: false, min: 0, max: 1_000_000 },
  { key: 'scattering_intensity', label: '原生散射强度', required: false, min: 0, max: 1_000_000 },
  { key: 'mie_scattering_scale', label: '原生米氏散射比例', required: false, min: 0, max: 1_000_000 },
  { key: 'rayleigh_scattering_scale', label: '原生瑞利散射比例', required: false, min: 0, max: 1_000_000 },
  { key: 'dust_storm', label: '原生沙尘强度（%）', required: false, min: 0, max: 100 },
] as const

export function environmentFieldLabel(field: string): string {
  const labels: Record<string, string> = {
    environment: '环境设置', 'environment.weather': '天气', 'environment.clockTime': '场景时刻',
    'environment.openScenario': '标准导出环境', 'environment.openScenario.source': '标准环境数据来源',
    'environment.openScenario.dateTime': '标准环境日期时间', 'environment.openScenario.cloudState': '标准环境云状态',
    'environment.openScenario.sun': '标准环境太阳参数', 'environment.openScenario.sun.azimuthRad': '标准太阳方位角',
    'environment.openScenario.sun.elevationRad': '标准太阳高度角', 'environment.openScenario.sun.intensity': '标准太阳照度',
    'environment.openScenario.fogVisualRangeM': '标准雾能见距离',
    'environment.openScenario.roadFrictionScaleFactor': '标准道路摩擦缩放',
    'environment.nativeWeather': 'CARLA 原生天气', 'environment.nativeWeather.source': '原生天气数据来源',
    'environment.nativeWeather.targetCarlaVersion': '目标 CARLA 版本',
    'environment.nativeWeather.parameters': '原生天气参数',
  }
  return labels[field] ?? nativeWeatherFields.find(row => field === 'environment.nativeWeather.parameters.' + row.key)?.label ?? '环境字段'
}
</script>
<script setup lang="ts">
import { cloneSceneValue } from './sceneDocument'

const props = defineProps<{ modelValue: SceneEnvironmentDraft; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: SceneEnvironmentDraft] }>()
const clouds: Record<SceneOpenScenarioEnvironment['cloudState'], string> = {
  skyOff: '关闭天空', free: '晴空', cloudy: '多云', overcast: '阴天', rainy: '雨云',
}
const sunFields = [
  { key: 'azimuthRad', label: '标准太阳方位角（弧度）', min: 0, max: 2 * Math.PI },
  { key: 'elevationRad', label: '标准太阳高度角（弧度）', min: -Math.PI / 2, max: Math.PI / 2 },
  { key: 'intensity', label: '标准太阳照度（勒克斯）', min: 0, max: undefined },
] as const

function enabled(group: 'openScenario' | 'nativeWeather', event: Event) {
  if (props.disabled) return
  const checked = (event.target as HTMLInputElement).checked
  if (checked === !!props.modelValue[group]) return
  const next = cloneSceneValue(props.modelValue)
  if (!checked) delete next[group]
  else if (group === 'openScenario') {
    next.openScenario = { source: '', dateTime: '', cloudState: '',
      sun: { azimuthRad: null, elevationRad: null, intensity: null }, fogVisualRangeM: null, roadFrictionScaleFactor: null }
  } else {
    next.nativeWeather = { source: '', targetCarlaVersion: '',
      parameters: Object.fromEntries(nativeWeatherFields.filter(row => row.required).map(row => [row.key, null])) }
  }
  emit('update:modelValue', next)
}
function text(group: 'openScenario' | 'nativeWeather', key: 'source' | 'dateTime' | 'cloudState' | 'targetCarlaVersion', event: Event) {
  if (props.disabled || !props.modelValue[group]) return
  const next = cloneSceneValue(props.modelValue)
  Object.assign(next[group]!, { [key]: (event.target as HTMLInputElement | HTMLSelectElement).value })
  emit('update:modelValue', next)
}
function numeric(group: 'sun' | 'openScenario' | 'nativeWeather', key: string, event: Event) {
  const input = event.target as HTMLInputElement
  if (props.disabled || !(group === 'nativeWeather' ? props.modelValue.nativeWeather : props.modelValue.openScenario)) return
  const next = cloneSceneValue(props.modelValue), value = input.value === '' ? null : input.valueAsNumber
  if (group === 'nativeWeather') {
    const parameters = next.nativeWeather!.parameters
    if (value === null && !nativeWeatherFields.some(row => row.key === key && row.required)) delete parameters[key]
    else parameters[key] = value
  } else if (group === 'sun') Object.assign(next.openScenario!.sun, { [key]: value })
  else Object.assign(next.openScenario!, { [key]: value })
  emit('update:modelValue', next)
}
</script>
<template>
  <div class="environment-evidence">
    <details :open="!!modelValue.openScenario">
      <summary>标准导出环境 <span>{{ modelValue.openScenario ? '已填写，应用时校验' : '未填写' }}</span></summary>
      <label class="enable"><input type="checkbox" aria-label="填写标准导出环境" :checked="!!modelValue.openScenario" :disabled="disabled" @change="enabled('openScenario', $event)"/>填写 OpenSCENARIO 环境参数</label>
      <p class="note">用于标准文件导出。数值须来自可复查资料；不根据天气名称补值。取消勾选会清除本次草稿的整段标准环境。</p>
      <fieldset v-if="modelValue.openScenario" :disabled="disabled" class="fields">
        <label class="full">数据来源<input aria-label="标准环境数据来源" :value="modelValue.openScenario.source" :disabled="disabled" maxlength="256" placeholder="可复查的场景档案、测量记录或天气资料" @input="text('openScenario', 'source', $event)"/></label>
        <label class="full">日期时间（本地时间，不含时区）<input aria-label="标准环境日期时间" :value="modelValue.openScenario.dateTime" :disabled="disabled" maxlength="64" placeholder="年-月-日T时:分:秒，可带小数秒" @input="text('openScenario', 'dateTime', $event)"/><small>按原始资料填写，不转换时区；已填写的场景时刻须与此处时、分一致。</small></label>
        <label>云状态<select aria-label="标准环境云状态" :value="modelValue.openScenario.cloudState" :disabled="disabled" @change="text('openScenario', 'cloudState', $event)"><option value="" disabled>请选择云状态</option><option v-for="(label,key) in clouds" :key="key" :value="key">{{ label }}</option></select></label>
        <label v-for="field in sunFields" :key="field.key">{{ field.label }}<input type="number" step="any" :aria-label="field.label" :min="field.min" :max="field.max" :value="modelValue.openScenario.sun[field.key] ?? ''" :disabled="disabled" @input="numeric('sun', field.key, $event)"/></label>
        <label>雾能见距离（米）<input aria-label="标准雾能见距离（米）" type="number" min="0" step="any" :value="modelValue.openScenario.fogVisualRangeM ?? ''" :disabled="disabled" @input="numeric('openScenario', 'fogVisualRangeM', $event)"/><small>须大于零。</small></label>
        <label>道路摩擦缩放（无量纲）<input aria-label="标准道路摩擦缩放" type="number" min="0" step="any" :value="modelValue.openScenario.roadFrictionScaleFactor ?? ''" :disabled="disabled" @input="numeric('openScenario', 'roadFrictionScaleFactor', $event)"/><small>须大于零，与道路材料 μ 分别填写，不能互相替代。</small></label>
      </fieldset>
    </details>
    <details :open="!!modelValue.nativeWeather">
      <summary>CARLA 原生天气 <span>{{ modelValue.nativeWeather ? '已填写，运行时仍须回读' : '未填写' }}</span></summary>
      <label class="enable"><input type="checkbox" aria-label="填写CARLA原生天气" :checked="!!modelValue.nativeWeather" :disabled="disabled" @change="enabled('nativeWeather', $event)"/>填写有来源的原生天气参数</label>
      <p class="note">为正式运行准备参数，不表示已向引擎下发或通过回读。与标准导出参数分别核对；取消勾选会清除本次草稿的整段原生天气。</p>
      <fieldset v-if="modelValue.nativeWeather" :disabled="disabled" class="fields">
        <label class="full">数据来源<input aria-label="原生天气数据来源" :value="modelValue.nativeWeather.source" :disabled="disabled" maxlength="256" placeholder="可复查的目标引擎天气档案或参数资料" @input="text('nativeWeather', 'source', $event)"/></label>
        <label class="full">目标版本<select aria-label="目标CARLA版本" :value="modelValue.nativeWeather.targetCarlaVersion" :disabled="disabled" @change="text('nativeWeather', 'targetCarlaVersion', $event)"><option value="" disabled>请选择目标版本</option><option value="1.0">CARLA 1.0</option><option value="0.9.16">CARLA 0.9.16</option></select></label>
        <label v-for="field in nativeWeatherFields" :key="field.key">{{ field.label }}<small>{{ field.required ? '必填' : '可选，留空省略' }}</small><input type="number" step="any" :aria-label="field.label" :value="modelValue.nativeWeather.parameters[field.key] ?? ''" :min="field.min" :max="field.max" :disabled="disabled" @input="numeric('nativeWeather', field.key, $event)"/></label>
      </fieldset>
    </details>
  </div>
</template>
<style scoped>
.environment-evidence{grid-column:1/-1;min-width:0}details{border-top:1px dashed #35505e;padding-top:14px;margin-top:6px}details+details{margin-top:18px}summary{cursor:pointer;color:#d5e8f2;font-size:13px;line-height:1.8}summary span{color:#89a7b8;font-size:10px;margin-left:10px}.fields{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px 24px;border:0;padding:5px 0 0;margin:0;min-width:0}label{display:flex;flex-direction:column;gap:7px;color:#a3bccb;font-size:11px;min-width:0}.full{grid-column:1/-1}input,select{width:100%;min-width:0;box-sizing:border-box;font:inherit;font-size:12px;padding:8px 11px;border:1px solid #3a5666;border-radius:6px;color:#dfedf6;background:#1b3342}.enable{flex-direction:row;align-items:center;margin-top:14px;cursor:pointer;line-height:1.8}.enable input{width:14px;height:14px;flex-shrink:0}.note,small{color:#8faab9;font-size:10px;line-height:1.8}.note{margin:10px 0 14px}input:disabled,select:disabled{opacity:.6}summary:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid #55b6ef;outline-offset:3px}@media(max-width:680px){.fields{grid-template-columns:minmax(0,1fr)}.full{grid-column:auto}summary span{display:block;margin-left:0}}
</style>
