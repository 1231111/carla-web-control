<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { readVehicleDynamics, type DynamicsProfileRef, type VehicleDynamicsProfile } from './vehicleDynamics'

const props = defineProps<{ profile?: DynamicsProfileRef; blueprintId: string }>()
const row = shallowRef<VehicleDynamicsProfile | null>(null), error = ref(''), loading = ref(false)
let controller: AbortController | undefined
const native = computed(() => row.value?.config.nativePhysics)
const parameters = computed(() => Object.keys(native.value?.params || {}))
watch(() => [props.profile?.resourceId, props.profile?.resourceVersion, props.blueprintId], async () => {
  controller?.abort(); row.value = null; error.value = ''; loading.value = false
  if (!props.profile) return
  const request = controller = new AbortController()
  loading.value = true
  try {
    const result = await readVehicleDynamics(props.profile, request.signal)
    if (request.signal.aborted) return
    if (result.blueprintId !== props.blueprintId) throw new Error('动力学档案与车辆蓝图不一致')
    row.value = result
  } catch (cause) {
    if (!request.signal.aborted) error.value = cause instanceof Error ? cause.message : '动力学档案未读回'
  } finally { if (!request.signal.aborted) loading.value = false }
}, { immediate: true })
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <section class="dynamics-summary" aria-label="车辆动力学档案">
    <h3>车辆动力学</h3>
    <template v-if="profile">
      <p class="binding">{{ profile.resourceId }} · v{{ profile.resourceVersion }}</p>
      <p v-if="loading" role="status">正在读取精确版本…</p>
      <p v-else-if="error" class="error" role="alert">{{ error }}；绑定保留，未确认参数可用。</p>
      <dl v-else-if="row">
        <dt>档案</dt><dd>{{ row.name }}</dd>
        <dt>目标引擎</dt><dd>{{ native?.targetCarlaVersion || '旧档案，需引擎预检' }}</dd>
        <dt>参数组</dt><dd>{{ parameters.length }} 组设计参数</dd>
        <dt>参数来源</dt><dd>{{ native?.source || '未标注' }}</dd>
      </dl>
      <p>此引用随车辆资产版本固定。修改动力学后，请先在资产库建立车辆新版本，再添加到场景。</p>
    </template>
    <p v-else>未绑定动力学档案。请在车辆资产创建流程中设计参数或选择已保存档案。</p>
    <a href="/assets">打开车辆资产库</a>
    <p class="evidence">设计与引用核验不代表已应用到 CARLA。运行时仍须按帧回读和恢复确认。</p>
  </section>
</template>

<style scoped>
.dynamics-summary{border-block:1px solid #334155;padding:12px 0;margin:12px 0;font-size:11px;line-height:1.65;color:#94a3b8}
h3{font-size:13px;font-weight:600;color:#f8fafc;margin:0 0 7px}.binding{overflow-wrap:anywhere;color:#cbd5e1}
dl{display:grid;grid-template-columns:62px 1fr;gap:5px 8px;margin:9px 0}dd{margin:0;overflow-wrap:anywhere;color:#d3dfeb}
dt{color:#94a3b8}a{color:#7dd3fc;text-decoration:none}.error{color:#fca5a5}.evidence{color:#c5ad7b}
</style>
