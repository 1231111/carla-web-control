<script setup lang="ts">
/** 动力学档案统一选择组件：工作站/制动/任务/计划/云控/直创 Run 共用。
 * 绑定值是冻结的 {type:'vehicle',id,version}；可选当前版或历史版
 * （历史版即冻结复现）。未绑定且 required 时中文拦截提示；蓝图不符
 * 的档案禁用并说明，不静默过滤。 */
import { computed } from 'vue'
import type { ManagedResource } from '../contracts/index'
import {
  dynamicsBindingOf, dynamicsProfileSummary, dynamicsProfileVersions,
  type DynamicsBinding,
} from '../nativeMass'

const props = withDefaults(defineProps<{
  resources: ManagedResource[]
  modelValue: DynamicsBinding | null
  label?: string
  required?: boolean
  disabled?: boolean
  /** 目标车辆蓝图（如 vehicle.tesla.model3）；不符的档案禁用。 */
  blueprintId?: string
  /** 允许「新建档案」空选项（工作站编辑器用）；正式任务入口不要开。 */
  allowNew?: boolean
  loading?: boolean
}>(), { label: '动力学档案', required: true, disabled: false, allowNew: false, loading: false })
const emit = defineEmits<{ 'update:modelValue': [value: DynamicsBinding | null] }>()

interface Option {
  value: string
  text: string
  binding: DynamicsBinding
  mismatch: boolean
}
const options = computed<Option[]>(() => props.resources
  .filter(row => row.type === 'vehicle')
  .flatMap(row => dynamicsProfileVersions(row).map(version => ({
    value: `${row.id}@${version.version}`,
    text: `${row.name} · v${version.version}${version.current ? '（当前版）' : '（历史版 · 冻结复现）'}`
      + ` · ${dynamicsProfileSummary(version.profile)}`
      + (props.blueprintId && version.profile.blueprintId !== props.blueprintId
        ? ' · 蓝图不一致，不可选' : ''),
    binding: dynamicsBindingOf(row.id, version.version),
    mismatch: !!props.blueprintId && version.profile.blueprintId !== props.blueprintId,
  }))))
const selectedValue = computed(() => props.modelValue
  ? `${props.modelValue.id}@${props.modelValue.version}` : '')
const selected = computed(() => options.value.find(row => row.value === selectedValue.value))
const selectedResource = computed(() => props.modelValue
  ? props.resources.find(row => row.id === props.modelValue?.id) : undefined)
const staleBinding = computed(() => !!props.modelValue && !selected.value)
function onChange(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  const option = options.value.find(row => row.value === value)
  emit('update:modelValue', option && !option.mismatch ? option.binding : null)
}
</script>

<template>
  <div class="dynamics-select" data-testid="dynamics-profile-select">
    <label>
      <span>{{ label }}<em v-if="required">（正式任务必须绑定）</em></span>
      <select :value="selectedValue" :aria-label="label" :disabled="disabled || loading"
        @change="onChange">
        <option value="">{{ allowNew ? '新建档案（保存时生成 v1）' : loading ? '正在读取动力学档案…' : '请选择动力学档案' }}</option>
        <option v-for="option in options" :key="option.value" :value="option.value"
          :disabled="option.mismatch">{{ option.text }}</option>
      </select>
    </label>
    <p v-if="selected && selectedResource" class="frozen" role="status">
      已冻结绑定：{{ selectedResource.name }} · v{{ modelValue?.version }}
      <template v-if="modelValue && modelValue.version < selectedResource.version">
        （历史版复现，当前版为 v{{ selectedResource.version }}）</template>
      。档案后续升版不影响本次任务/Run。
    </p>
    <p v-else-if="staleBinding" role="alert">
      已绑定的动力学档案 v{{ modelValue?.version }} 不在当前目录中（可能已删除或版本不存在），请重新选择后再继续。
    </p>
    <p v-else-if="required && !allowNew" role="alert">
      未绑定动力学档案：正式任务必须绑定动力学档案（冻结版本）后才能保存/创建，请先选择。
    </p>
    <p v-if="!loading && !options.length" class="hint">
      暂无可用动力学档案，请先在仿真工作站「动力学」弹窗中创建并保存档案。
    </p>
  </div>
</template>

<style scoped>
.dynamics-select { display: grid; gap: 4px; min-width: 0; }
label { display: grid; gap: 4px; min-width: 0; font-size: 12px; color: var(--aw-color-text-secondary); }
label em { font-style: normal; color: var(--aw-color-warning, #d8a13a); }
select { padding: 7px 10px; border: 1px solid var(--aw-color-border, var(--bench-edge, #3a454c));
  border-radius: 4px; font: inherit; min-width: 0; width: 100%;
  color: var(--aw-color-text-primary); background: var(--aw-color-panel-secondary, var(--bench-inset, transparent)); }
p { margin: 0; font-size: 12px; line-height: 1.6; }
p[role=alert] { color: var(--aw-color-warning, #d8a13a); }
.frozen { color: var(--aw-color-text-secondary); }
.hint { color: var(--aw-color-text-secondary); }
</style>
