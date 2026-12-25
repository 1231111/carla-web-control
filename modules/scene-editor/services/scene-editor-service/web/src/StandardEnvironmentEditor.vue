<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { validateStandardEnvironment, validateEnvironmentConsistency } from './standardEnvironment'
const props = defineProps<{ environment: Record<string, any>; disabled?: boolean }>()
const emit = defineEmits<{ apply: [environment: Record<string, any>] }>()
const error = ref(''), weather = ref('clear')
const form = reactive<any>({ dateTime: '', animation: false, cloudState: '', sun: { intensityLux: null, azimuthRad: null, elevationRad: null }, fogVisualRangeM: null, precipitation: { type: '', intensity: null }, source: { kind: '', reference: '', sourceSha256: '' } })
watch(() => props.environment, environment => {
  weather.value = environment.weather
  const standard = environment.standardDefinition
  if (standard) Object.assign(form, JSON.parse(JSON.stringify(standard)))
  else Object.assign(form, { dateTime: '', animation: false, cloudState: '', sun: { intensityLux: null, azimuthRad: null, elevationRad: null }, fogVisualRangeM: null, precipitation: { type: '', intensity: null }, source: { kind: '', reference: '', sourceSha256: '' } })
}, { immediate: true, deep: true })
function apply() {
  error.value = ''
  try {
    const value = JSON.parse(JSON.stringify(form)); delete value.schemaVersion
    if (!value.source.sourceSha256) delete value.source.sourceSha256
    if (value.dateTime.length === 16) value.dateTime += ':00'
    const standard = validateStandardEnvironment({ schemaVersion: 'aw-hil.standard-environment-definition/1', ...value })
    const next = { ...props.environment, weather: weather.value, standardDefinition: standard, clockTime: standard.dateTime.slice(11,16), rain: standard.precipitation.type === 'rain' ? standard.precipitation.intensity : null, snow: standard.precipitation.type === 'snow' ? standard.precipitation.intensity : null }
    validateEnvironmentConsistency(next); emit('apply', next)
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '标准环境不完整' }
}
</script>
<template>
  <details class="standard-environment"><summary>标准导出环境 · {{ environment.standardDefinition ? '已配置' : '待填写' }}</summary>
    <p>日期、光照、雾和降水使用明确设计值；不会自动套用天气模板。应用作为一次可撤销编辑。</p>
    <fieldset :disabled="disabled"><label>天气分类<select v-model="weather"><option v-for="(label,key) in {clear:'晴',cloudy:'阴',rain:'雨',snow:'雪',fog:'雾',night:'夜晚',dawn:'黎明',dusk:'黄昏'}" :key="key" :value="key">{{ label }}</option></select></label>
      <label>日期时间<input aria-label="标准环境日期时间" type="datetime-local" step="1" v-model="form.dateTime"/></label>
      <label>随仿真推进时间<input type="checkbox" v-model="form.animation"/></label>
      <label>标准云况<select aria-label="标准云况" v-model="form.cloudState"><option disabled value="">请选择</option><option v-for="(label,key) in {skyOff:'关闭天空',free:'晴空',cloudy:'多云',overcast:'阴天',rainy:'雨云'}" :key="key" :value="key">{{ label }}</option></select></label>
      <label v-for="(label,key) in {intensityLux:'太阳照度（lux）',azimuthRad:'太阳方位角（rad）',elevationRad:'太阳高度角（rad）'}" :key="key">{{ label }}<input :aria-label="label" type="number" step="any" v-model.number="form.sun[key]"/></label>
      <label>雾可视距离（米）<input aria-label="雾可视距离（米）" type="number" step="any" v-model.number="form.fogVisualRangeM"/></label>
      <label>降水种类<select aria-label="标准降水种类" v-model="form.precipitation.type"><option disabled value="">请选择</option><option value="dry">无降水</option><option value="rain">雨</option><option value="snow">雪</option></select></label><label>降水强度（0–1）<input aria-label="标准降水强度" type="number" step="any" v-model.number="form.precipitation.intensity"/></label>
      <label>来源类型<select aria-label="标准环境来源类型" v-model="form.source.kind"><option disabled value="">请选择</option><option value="design">设计</option><option value="measured">测量</option></select></label><label>来源记录<input aria-label="标准环境来源记录" v-model="form.source.reference" maxlength="256"/></label><label>来源 SHA256（可选）<input v-model="form.source.sourceSha256" maxlength="64"/></label>
      <button @click="apply">应用标准环境</button><button v-if="environment.standardDefinition" @click="emit('apply',{standardDefinition:null})">移除标准环境定义</button>
    </fieldset><p v-if="error" role="alert" class="warning">{{ error }}</p>
  </details>
</template>
<style scoped>
.standard-environment{border-top:1px solid #334155;padding:12px 0;font-size:12px}.standard-environment summary{cursor:pointer;color:#9ac7e0}.standard-environment p{line-height:1.7;color:#94a3b8}.standard-environment label{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:10px 0}.standard-environment input,.standard-environment select{width:235px;max-width:55%;background:#163243;color:#eef6f8;border:1px solid #3a6173;padding:7px;border-radius:5px;box-sizing:border-box}.standard-environment input[type=checkbox]{width:auto}.standard-environment fieldset{border:0;padding:0;margin:0}
</style>
