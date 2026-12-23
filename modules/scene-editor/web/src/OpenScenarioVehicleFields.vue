<script lang="ts">
export interface OpenScenarioVehicleDraft {
  source: string
  performance: { maxSpeedMps: number | null; maxAccelerationMps2: number | null; maxDecelerationMps2: number | null }
  frontAxle: { maxSteering: number | null; wheelDiameter: number | null; trackWidth: number | null; positionX: number | null; positionZ: number | null }
  rearAxle: OpenScenarioVehicleDraft['frontAxle']
}
</script>
<script setup lang="ts">
const props = defineProps<{ modelValue?: OpenScenarioVehicleDraft; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: OpenScenarioVehicleDraft | undefined] }>()
const performanceFields = [
  { key: 'maxSpeedMps', label: '最大速度（m/s）' },
  { key: 'maxAccelerationMps2', label: '最大加速度（m/s²）' },
  { key: 'maxDecelerationMps2', label: '最大减速度（m/s²）' },
] as const
const axleFields = [
  { key: 'maxSteering', label: '最大转角（rad）' },
  { key: 'wheelDiameter', label: '车轮直径（m）' },
  { key: 'trackWidth', label: '轮距（m）' },
  { key: 'positionX', label: '纵向位置 X（m）' },
  { key: 'positionZ', label: '垂向位置 Z（m）' },
] as const
const axles = [{ key: 'frontAxle', label: '前轴' }, { key: 'rearAxle', label: '后轴' }] as const
function empty(): OpenScenarioVehicleDraft {
  const axle = () => ({ maxSteering: null, wheelDiameter: null, trackWidth: null, positionX: null, positionZ: null })
  return { source: '', performance: { maxSpeedMps: null, maxAccelerationMps2: null, maxDecelerationMps2: null }, frontAxle: axle(), rearAxle: axle() }
}
function copy(): OpenScenarioVehicleDraft {
  const value = props.modelValue!
  return { source: value.source, performance: { ...value.performance }, frontAxle: { ...value.frontAxle }, rearAxle: { ...value.rearAxle } }
}
function toggle(event: Event) {
  if (props.disabled) return
  emit('update:modelValue', (event.target as HTMLInputElement).checked ? empty() : undefined)
}
function source(event: Event) {
  if (props.disabled || !props.modelValue) return
  emit('update:modelValue', { ...copy(), source: (event.target as HTMLInputElement).value })
}
function number(group: 'performance' | 'frontAxle' | 'rearAxle', key: string, event: Event) {
  if (props.disabled || !props.modelValue) return
  const input = event.target as HTMLInputElement, value = input.value === '' ? null : input.valueAsNumber
  const next = copy()
  Object.assign(next[group], { [key]: value })
  emit('update:modelValue', next)
}
</script>
<template>
  <section class="osc-vehicle" aria-label="OpenSCENARIO 车辆目录">
    <h4>OpenSCENARIO 车辆目录</h4>
    <label class="enable"><input type="checkbox" aria-label="填写 OpenSCENARIO 车辆目录" :checked="!!modelValue" :disabled="disabled" @change="toggle"/>填写标准导出所需的性能与轴几何</label>
    <p class="hint">目录独立于运行时动力学。请按建模档案或测量记录填写；页面不推算标定值。未提供完整目录的车辆不能通过标准场景导出。</p>
    <template v-if="modelValue">
      <label class="source">目录数据来源<input aria-label="OpenSCENARIO 目录数据来源" :value="modelValue.source" :disabled="disabled" maxlength="256" placeholder="可复查的模型档案、测量记录或参数资料" @input="source"/></label>
      <fieldset :disabled="disabled"><legend>性能上限</legend><div class="grid"><label v-for="field in performanceFields" :key="field.key">{{ field.label }}<input :aria-label="field.label" type="number" step="any" min="0" :value="modelValue.performance[field.key]" @input="number('performance', field.key, $event)"/></label></div></fieldset>
      <fieldset v-for="axle in axles" :key="axle.key" :disabled="disabled"><legend>{{ axle.label }}</legend><div class="grid"><label v-for="field in axleFields" :key="field.key">{{ field.label }}<input :aria-label="`${axle.label}${field.label}`" type="number" step="any" :min="['maxSteering','wheelDiameter','trackWidth'].includes(field.key) ? 0 : undefined" :max="field.key === 'maxSteering' ? Math.PI / 2 : undefined" :value="modelValue[axle.key][field.key]" @input="number(axle.key, field.key, $event)"/></label></div></fieldset>
      <p class="hint">转角使用弧度（0 至 π/2）；速度、加减速度、直径和轮距须为正数；轴位置按模型局部坐标以米填写，允许明确的零值。</p>
    </template>
  </section>
</template>
<style scoped>
.osc-vehicle{margin-top:20px;border-top:1px solid #2b475a;padding-top:5px}h4{font-size:12px;font-weight:500;margin:14px 0 10px}.enable{display:flex;align-items:center;gap:8px;font-size:11px;color:#b2c8d5}.enable input{margin:0}.hint{font-size:11px;line-height:1.8;color:#91acbc}.source,.grid label{display:flex;flex-direction:column;gap:6px;font-size:11px;color:#b2c8d5}.source{margin:12px 0}input{box-sizing:border-box;width:100%;min-width:0;font:inherit;border:1px solid #3b5a6f;border-radius:6px;background:#1b374a;color:#e2eef6;padding:8px}.enable input{width:auto}input:disabled,fieldset:disabled{opacity:.45}fieldset{min-width:0;border:1px solid #2b475a;border-radius:6px;margin:14px 0;padding:12px}legend{font-size:11px;color:#b2c8d5;padding:0 5px}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}@media(max-width:850px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:500px){.grid{grid-template-columns:1fr}}
</style>
