<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import type { ScenarioDetail } from '../../scenarios/contracts/index'
import type { Project } from '../../projects/contracts/index'
import type { AssetReference } from '../contracts/index'
import { sceneAssetManagement as api } from '../api/management'
import { definiteWriteRejection, messageOf } from '../models/management'
const props = defineProps<{ reference: AssetReference }>()
const emit = defineEmits<{ saved: []; busy: [value: boolean] }>()
const record = shallowRef<ScenarioDetail>(), projects = ref<Project[]>([])
const project = ref(''), code = ref(''), status = ref(''), resources = ref('')
const loading = ref(false), saving = ref(false), uncertain = ref(false), error = ref(''), notice = ref('')
let generation = 0
const current = computed(() => record.value?.currentVersionId === props.reference.version)
async function load() {
  const sequence = ++generation, identity = props.reference.id
  record.value = undefined; loading.value = true; error.value = ''; notice.value = ''
  try {
    const [value, listing] = await Promise.all([api.scenario(identity), api.projects()])
    if (sequence !== generation) return
    if (value.id !== identity) throw new Error('场景元数据身份不一致')
    record.value = value; projects.value = listing.projects
    project.value = value.projectId ?? ''; code.value = value.code ?? ''
    status.value = value.status ?? 'draft'; resources.value = (value.resourceIds ?? []).join(', ')
    if (uncertain.value) notice.value = '已只读核对原场景。请核对以下元数据；原操作结果未知，禁止自动重发。'
  } catch (cause) { if (sequence === generation) error.value = messageOf(cause) }
  finally { if (sequence === generation) loading.value = false }
}
async function save() {
  if (!record.value || !current.value || saving.value || uncertain.value) return
  saving.value = true; emit('busy', true); error.value = ''
  try {
    await api.updateScenario(record.value.id, { projectId: project.value, code: code.value.trim() || undefined,
      status: status.value, resourceIds: resources.value.split(',').map(value => value.trim()).filter(Boolean) })
    notice.value = '场景元数据已保存；冻结与已运行版本保持原有记录。'; emit('saved')
  } catch (cause) {
    uncertain.value = !definiteWriteRejection(cause)
    error.value = uncertain.value ? '保存结果未知，请只读核对原场景，禁止重复提交。' : messageOf(cause)
  } finally { saving.value = false; emit('busy', false) }
}
watch(() => props.reference, () => { uncertain.value = false; void load() }, { immediate: true })
onBeforeUnmount(() => { generation++ })
</script>
<template>
  <section class="record-form" aria-label="场景档案管理">
    <p v-if="loading" role="status">读取场景当前元数据…</p><p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="record && !current">历史版本只读；返回当前版本后可管理项目、状态与资源关联。</p>
    <form v-if="record && current" @submit.prevent="save"><fieldset :disabled="saving || uncertain">
      <legend>场景归属与引用</legend>
      <label>所属项目<select v-model="project" aria-label="所属项目"><option value="">未分配</option><option v-for="item in projects" :key="item.id" :value="item.id">{{ item.name }}</option></select></label>
      <label>项目内编码<input v-model="code" aria-label="场景编码" /></label>
      <label>状态<select v-model="status" aria-label="场景状态"><option value="draft">草稿</option><option value="active">已发布</option><option value="archived">已归档</option></select></label>
      <label>关联资源编号（英文逗号分隔）<input v-model="resources" aria-label="关联资源编号" /></label>
      <button type="submit">{{ saving ? '保存中…' : '保存场景元数据' }}</button>
    </fieldset></form>
    <button v-if="uncertain" type="button" :disabled="loading" @click="load">只读核对原场景</button>
  </section>
</template>
<style scoped src="./record-forms.css"></style>
