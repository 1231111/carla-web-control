<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import type { ResourceType } from '../../resource-library/contracts/index'
import { sceneAssetManagement as api } from '../api/management'
import { definiteWriteRejection, jsonObject, messageOf } from '../models/management'
const props = defineProps<{ mode: 'create' | 'import'; resourceType?: ResourceType }>()
const emit = defineEmits<{ saved: []; busy: [value: boolean] }>()
const type = ref<ResourceType>('vehicle'), name = ref(''), config = ref(''), content = ref('')
const saving = ref(false), reading = ref(false), uncertain = ref(false), error = ref('')
let generation = 0
function reset() {
  generation++; type.value = props.resourceType ?? 'vehicle'; name.value = content.value = error.value = ''
  config.value = JSON.stringify(type.value === 'vehicle' ? { model: 'ferrari-488' }
    : type.value === 'sensor' ? { sensorType: 'camera' } : { weather: 'clear', friction: .8 }, null, 2)
  reading.value = uncertain.value = false
}
async function readFile(event: Event) {
  const input = event.target as HTMLInputElement, file = input.files?.[0]
  input.value = ''; content.value = ''; error.value = ''
  const sequence = ++generation
  if (!file || saving.value) return
  if (!file.size || file.size > 2 * 1024 * 1024) { error.value = '请选择非空且不超过 2 MiB 的 JSON 文件'; return }
  reading.value = true
  try { const text = await file.text(); if (sequence === generation) content.value = text }
  catch { if (sequence === generation) error.value = '无法读取文件，请重新选择或粘贴 JSON' }
  finally { if (sequence === generation) reading.value = false }
}
async function save() {
  if (saving.value || reading.value || uncertain.value) return
  let payload: Record<string, unknown>
  try {
    payload = props.mode === 'create' ? { type: type.value, name: name.value, config: jsonObject(config.value) } : jsonObject(content.value)
    const resource = payload.resource && typeof payload.resource === 'object' ? payload.resource as Record<string, unknown> : payload
    if (props.resourceType && resource.type !== props.resourceType) throw new Error('导入类型与当前筛选不一致，请切换类型后再导入')
  } catch (cause) { error.value = messageOf(cause); return }
  saving.value = true; error.value = ''; emit('busy', true)
  try {
    if (props.mode === 'create') await api.createResource(payload as any)
    else await api.importResource(payload)
    emit('saved')
  } catch (cause) {
    uncertain.value = !definiteWriteRejection(cause)
    error.value = uncertain.value ? '新建结果未知，请关闭后只读刷新目录核对；禁止重复提交同一操作。' : messageOf(cause)
  } finally { saving.value = false; emit('busy', false) }
}
watch([() => props.mode, () => props.resourceType], reset, { immediate: true })
onBeforeUnmount(() => { generation++ })
</script>
<template>
  <section class="record-form" :aria-label="mode === 'create' ? '新建资源档案' : '导入资源档案'">
    <p>这里只登记档案，不会立即应用到引擎。车辆动力学和传感器安装等参数继续在任务配置中选择。</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <form @submit.prevent="save"><fieldset :disabled="saving || reading || uncertain">
      <legend>{{ mode === 'create' ? '新建资源档案' : '导入 JSON 并新建资源' }}</legend>
      <template v-if="mode === 'create'"><label>资源类型<select v-model="type" aria-label="新资源类型" :disabled="!!resourceType">
        <option value="vehicle">车辆</option><option value="sensor">传感器</option><option value="environment">环境</option></select></label>
        <label>资源名称<input v-model="name" aria-label="新资源名称" /></label>
        <label>配置 JSON<textarea v-model="config" aria-label="新资源配置 JSON" rows="7" /></label></template>
      <template v-else><label>本地 JSON（最多 2 MiB）<input type="file" accept=".json,application/json" @change="readFile" /></label>
        <label>{{ reading ? '正在读取文件…' : '核对文件或粘贴 JSON' }}<textarea v-model="content" aria-label="导入资源 JSON" rows="7" /></label>
        <p>导入永远新建资源编号和第 1 版，保留已有资源及历史。</p></template>
      <button type="submit">{{ saving ? '提交中…' : mode === 'create' ? '新建档案' : '核对后导入' }}</button>
    </fieldset></form>
  </section>
</template>
<style scoped src="./record-forms.css"></style>
