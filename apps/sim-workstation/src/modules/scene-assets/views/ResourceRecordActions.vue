<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import type { ResourceDetail } from '../../resource-library/contracts/index'
import { VehiclePhysicsDetail, resourceCapabilitySummary } from '../../resource-library/api/index'
import type { AssetReference } from '../contracts/index'
import { sceneAssetManagement as api } from '../api/management'
import { definiteWriteRejection, jsonObject, messageOf } from '../models/management'
const props = defineProps<{ reference: AssetReference }>()
const emit = defineEmits<{ saved: []; deleted: []; busy: [value: boolean] }>()
const record = shallowRef<ResourceDetail>(), name = ref(''), config = ref('')
const loading = ref(false), saving = ref(false), uncertain = ref(false), confirming = ref(false), error = ref(''), notice = ref('')
let generation = 0
const current = computed(() => record.value?.version === props.reference.version)
const editable = computed(() => current.value && record.value?.type !== 'vehicle')
const physicsRecord = computed(() => {
  const value = record.value
  if (!value || value.type !== 'vehicle' || current.value) return value
  const historical = value.history.find(row => row.version === props.reference.version)
  const config = historical?.config
  if (!config || typeof config !== 'object' || Array.isArray(config)) return undefined
  return { ...value, version: Number(props.reference.version), config: config as Record<string, unknown>, history: [] }
})
async function load() {
  const sequence = ++generation, identity = props.reference.id
  loading.value = true; record.value = undefined; error.value = ''; confirming.value = false
  try {
    const value = await api.resource(identity)
    if (sequence !== generation) return
    if (value.id !== identity) throw new Error('资源元数据身份不一致')
    record.value = value; name.value = value.name; config.value = JSON.stringify(value.config, null, 2)
    if (uncertain.value) notice.value = '已只读核对原资源，原操作结果未知，禁止自动重发。'
  } catch (cause) { if (sequence === generation) error.value = messageOf(cause) }
  finally { if (sequence === generation) loading.value = false }
}
async function write(action: 'save' | 'delete') {
  if (!record.value || !editable.value || saving.value || uncertain.value || action === 'delete' && !confirming.value) return
  let parsed: Record<string, unknown> | undefined
  try { if (action === 'save') parsed = jsonObject(config.value) } catch (cause) { error.value = messageOf(cause); return }
  const target = record.value
  saving.value = true; emit('busy', true); error.value = ''
  try {
    if (action === 'save') {
      const value = await api.updateResource(target.id, { name: name.value, config: parsed, expectedVersion: target.version })
      notice.value = `资源已保存为第 ${value.version} 版；旧版本保留。`; emit('saved')
    } else { await api.deleteResource(target.id); emit('deleted') }
  } catch (cause) {
    uncertain.value = !definiteWriteRejection(cause)
    error.value = uncertain.value ? '操作结果未知，只能只读核对原资源，禁止重复发送。' : messageOf(cause)
  } finally { saving.value = false; emit('busy', false) }
}
async function exportRecord() {
  if (!record.value || saving.value) return
  try { await api.exportResource(record.value.id); notice.value = '当前资源及历史记录已导出。' }
  catch (cause) { error.value = messageOf(cause) }
}
watch(() => props.reference, () => { uncertain.value = false; notice.value = ''; void load() }, { immediate: true })
onBeforeUnmount(() => { generation++ })
</script>
<template>
  <section class="record-form" aria-label="资源档案管理"><p v-if="loading" role="status">读取资源引用与当前版本…</p>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <template v-if="record"><p>当前原档案能力：{{ resourceCapabilitySummary(record) }}</p><p>当前引用 {{ record.referenceCount }} 处：{{ record.referencedBy.map(row => row.name ?? row.id).join('、') || '无' }}</p>
      <p v-if="!current">历史版本只读；编辑、导出与删除针对当前原档案，不覆盖历史配置。</p>
      <p v-if="record.type === 'vehicle'">车辆参数在任务配置中编辑；这里仅核对物理档案与版本。</p>
      <VehiclePhysicsDetail v-if="record.type === 'vehicle' && physicsRecord" :key="physicsRecord.id + ':' + physicsRecord.version" :resource="physicsRecord" />
      <p v-if="record.history.length">历史版本：{{ record.history.map(row => '第 ' + row.version + ' 版').join('、') }}</p>
      <form v-if="editable" @submit.prevent="write('save')"><fieldset :disabled="saving || uncertain">
        <legend>资源元数据与配置</legend><label>名称<input v-model="name" aria-label="资源名称" /></label>
        <label>配置 JSON（保存后升版）<textarea v-model="config" aria-label="资源配置 JSON" rows="6" /></label>
        <p>配置保存不会立即写入引擎；任务配置、冻结和运行分开完成。</p><button type="submit">保存资源新版本</button>
      </fieldset></form>
      <button type="button" data-testid="resource-export" :disabled="saving" @click="exportRecord">导出当前原档案 JSON</button>
      <button v-if="editable" type="button" data-testid="resource-delete-request" :disabled="saving || uncertain" @click="confirming = true">删除资源</button>
      <p v-if="confirming">删除当前资源？被场景、计划或任务引用时后端会拒绝。
        <button type="button" data-testid="resource-delete-confirm" :disabled="saving || uncertain" @click="write('delete')">确认删除</button>
        <button type="button" :disabled="saving" @click="confirming = false">取消</button></p>
    </template>
    <button v-if="uncertain" type="button" data-testid="reconcile-resource" :disabled="loading" @click="load">只读核对原资源</button>
  </section>
</template>
<style scoped src="./record-forms.css"></style>
