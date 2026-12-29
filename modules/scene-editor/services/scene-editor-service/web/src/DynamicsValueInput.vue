<script setup lang="ts">
import { computed } from 'vue'
const props = defineProps<{ field: string; modelValue?: any; disabled?: boolean }>()
const dispatch = defineEmits<{ 'update:modelValue': [value: any] }>()
// A queued input must also respect a lock that became active after focus.
function emit(event: 'update:modelValue', value: any) {
  if (!props.disabled) dispatch(event, value)
}
const isBoolean = computed(() => props.field === 'useAutomaticGears' || /Enabled$/.test(props.field))
const isCurve = computed(() => ['torqueCurve', 'steeringCurve'].includes(props.field))
const isGear = computed(() => ['forwardGearRatios', 'reverseGearRatios'].includes(props.field))
const differentialOptions = [
  { value: 0, label: '未定义（原生值）' }, { value: 1, label: '四轮驱动' },
  { value: 2, label: '前轮驱动' }, { value: 3, label: '后轮驱动' },
]
const rows = computed<any[]>(() => Array.isArray(props.modelValue) ? props.modelValue : [])
function chooseDifferential(event: Event) {
  if (props.disabled) return
  const value = (event.target as HTMLSelectElement).value
  if (['0', '1', '2', '3'].includes(value)) emit('update:modelValue', Number(value))
}
function numeric(event: Event) { const text = (event.target as HTMLInputElement).value; return text === '' ? null : Number(text) }
function update(index: number, value: any, axis?: number) {
  const next = rows.value.map(row => Array.isArray(row) ? [...row] : row)
  if (axis === undefined) next[index] = value; else next[index][axis] = value
  emit('update:modelValue', next)
}
function remove(index: number) {
  emit('update:modelValue', rows.value.filter((_, i) => index !== i))
}
</script>
<template>
  <select v-if="isBoolean" :value="modelValue === true ? 'true' : modelValue === false ? 'false' : ''" :disabled="disabled" @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value === '' ? null : ($event.target as HTMLSelectElement).value === 'true')"><option value="" disabled>请选择</option><option value="true">开启</option><option value="false">关闭</option></select>
  <select v-else-if="field === 'differentialType'" aria-label="差速器驱动类型" :value="modelValue ?? ''" :disabled="disabled" @change="chooseDifferential"><option value="" disabled>请选择</option><option v-for="option in differentialOptions" :key="option.value" :value="option.value">{{ option.value }} · {{ option.label }}</option></select>
  <div v-else-if="isCurve || isGear" class="points"><div v-if="isCurve" class="columns"><span>{{ field === 'torqueCurve' ? '转速（r/min）' : '车速（km/h）' }}</span><span>{{ field === 'torqueCurve' ? '扭矩（N·m）' : '转向倍率' }}</span></div><div v-for="(row,index) in rows" :key="index" class="point"><template v-if="isCurve"><input type="number" step="any" :aria-label="`第${index+1}点横坐标`" :value="row[0] ?? ''" :disabled="disabled" @input="update(index, numeric($event), 0)"/><input type="number" step="any" :aria-label="`第${index+1}点纵坐标`" :value="row[1] ?? ''" :disabled="disabled" @input="update(index, numeric($event), 1)"/></template><label v-else>第 {{ index + 1 }} 挡<input type="number" step="any" :value="row ?? ''" :disabled="disabled" @input="update(index, numeric($event))"/></label><button type="button" :disabled="disabled" @click="remove(index)" :aria-label="`删除第${index+1}${isCurve ? '点' : '挡'}`">×</button></div><button type="button" :disabled="disabled || rows.length >= (isGear ? 12 : 32)" @click="emit('update:modelValue', [...rows, isCurve ? [null,null] : null])">{{ isCurve ? '添加曲线点' : '添加挡位' }}</button><small v-if="isCurve">横坐标严格递增；数值及范围由主平台再次校验。</small><small v-else>前进挡填正值，倒挡填负值。</small></div>
  <input v-else type="number" step="any" :value="modelValue ?? ''" :disabled="disabled" placeholder="填写有来源的数值" @input="emit('update:modelValue', numeric($event))"/>
</template>
<style scoped>
input,select,button{box-sizing:border-box;min-width:0;font:inherit;font-size:12px;background:#192f3e;color:#e8f1f5;border:1px solid #3b586b;border-radius:5px;padding:7px}input,select{width:100%}button{cursor:pointer}input:disabled,button:disabled,select:disabled{opacity:.45;cursor:default}.points{display:flex;flex-direction:column;gap:7px}.point,.columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 27px;gap:6px}.point>label{display:flex;align-items:center;gap:8px;grid-column:1/3;font-size:11px;white-space:nowrap}.point button{padding:0}.columns{font-size:10px;color:#90adbe}.points>button{align-self:flex-start;font-size:11px}.points small{font-size:10px;line-height:1.6;color:#8ba6b6}
</style>
