<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { dynamicsModel, loadVehicleDynamics, readVehicleDynamics, type DynamicsProfileRef, type VehicleDynamicsProfile } from './vehicleDynamics'

const props = defineProps<{ blueprintId: string; modelValue?: DynamicsProfileRef; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: DynamicsProfileRef | undefined] }>()
const rows = shallowRef<VehicleDynamicsProfile[]>([]), selected = shallowRef<VehicleDynamicsProfile | null>(null)
const loading = ref(false), error = ref(''); let controller: AbortController | undefined, revision = 0
const eligible = computed(() => rows.value.filter(row => row.blueprintId === props.blueprintId))
const key = (row: DynamicsProfileRef) => `${row.resourceId}@${row.resourceVersion}`
const choices = computed(() => selected.value && !eligible.value.some(row => key(row) === key(selected.value!)) ? [selected.value, ...eligible.value] : eligible.value)
async function refresh() {
  controller?.abort(); controller = new AbortController(); const current = ++revision, signal = controller.signal
  loading.value = true; error.value = ''; selected.value = null
  try {
    const [list, exact] = await Promise.all([loadVehicleDynamics(signal), props.modelValue ? readVehicleDynamics(props.modelValue, signal) : Promise.resolve(null)])
    if (signal.aborted || current !== revision) return
    rows.value = list; selected.value = exact
    if (exact && exact.blueprintId !== props.blueprintId) error.value = '当前动力学档案与车辆蓝图不一致，请重新选择匹配版本'
  } catch (cause) { if (!signal.aborted && current === revision) { rows.value = []; error.value = cause instanceof Error ? cause.message : '动力学档案读取失败；原绑定保持不变' } }
  finally { if (current === revision) loading.value = false }
}
function choose(event: Event) {
  if (props.disabled || loading.value) return
  const value = (event.target as HTMLSelectElement).value
  const row = choices.value.find(row => key(row) === value && row.blueprintId === props.blueprintId)
  if (!value) { emit('update:modelValue', undefined); return }
  if (row) emit('update:modelValue', { resourceId: row.resourceId, resourceVersion: row.resourceVersion, resourceType: 'vehicle' })
}
watch(() => [props.blueprintId, props.modelValue?.resourceId, props.modelValue?.resourceVersion], () => void refresh(), { immediate: true })
onBeforeUnmount(() => { revision++; controller?.abort() })
</script>
<template>
  <section class="dynamics-select"><div class="select-row"><label>动力学档案版本<select aria-label="动力学档案版本" :value="modelValue ? key(modelValue) : ''" :disabled="disabled || loading" @change="choose"><option value="">未绑定动力学档案</option><option v-if="modelValue && !choices.some(row => key(row) === key(modelValue!))" :value="key(modelValue)">{{ modelValue.resourceId }} · 第 {{ modelValue.resourceVersion }} 版（读取待确认）</option><option v-for="row in choices" :key="key(row)" :value="key(row)" :disabled="row.blueprintId !== blueprintId">{{ row.name }} · 第 {{ row.resourceVersion }} 版 · CARLA {{ row.config.nativePhysics.targetCarlaVersion || '未声明' }}</option></select></label><button type="button" :disabled="disabled || loading" @click="refresh">{{ loading ? '读取中…' : '刷新档案' }}</button></div><p v-if="error" role="alert" class="error">{{ error }}</p><div v-if="selected" class="summary"><span>蓝图 {{ selected.blueprintId }}</span><span>来源 {{ selected.config.nativePhysics.source }}</span><span>{{ Object.keys(selected.config.nativePhysics.params ?? (selected.config.nativePhysics.schemaVersion === 'aw-hil.native-mass/1' ? { massKg: selected.config.nativePhysics.massKg } : {})).length }} 组显式参数 · 未选项沿用蓝图</span></div><p v-else-if="!loading && !error && !eligible.length" class="hint">{{ dynamicsModel(blueprintId) ? '当前蓝图尚无动力学档案，可先创建设计档案。' : '该蓝图尚未接入原生动力学，可登记待接入资产；完成精确原生资产与动力学绑定前不能正式运行。' }}</p></section>
</template>
<style scoped>
.dynamics-select{font-size:12px}.select-row{display:flex;gap:10px;align-items:flex-end}.select-row label{display:flex;flex-direction:column;gap:7px;flex:1;min-width:0;color:#b5cbd8}select,button{font:inherit;border:1px solid #3b586b;border-radius:6px;padding:8px;color:#e4f0f5;background:#1b3445;min-width:0}select{width:100%}button{cursor:pointer;white-space:nowrap}button:disabled,select:disabled{opacity:.5;cursor:default}.summary{display:flex;flex-direction:column;gap:5px;color:#9eb8c6;margin-top:10px;overflow-wrap:anywhere}.error{color:#ffc6b7;line-height:1.7}.hint{color:#90aab9;line-height:1.7}
</style>
