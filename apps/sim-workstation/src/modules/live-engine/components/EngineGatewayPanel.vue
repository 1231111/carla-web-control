<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AwButton, AwPanel } from '../../../shared/components'
import type { LiveObject } from '../models/merge'
import { createGatewayObserver, currentGatewaySource, sameGatewaySource } from '../services/engineGateway'

const props = defineProps<{ status: LiveObject | null; sensorFeed: LiveObject | null; statusReceivedAtMs: number }>()
const observer = createGatewayObserver(), { observation, receivedAt, loading, error } = observer
const now = ref(performance.now()), session = computed(() => observation.value?.session ?? null)
const source = computed(() => currentGatewaySource(props.status, props.sensorFeed, props.statusReceivedAtMs, now.value))
const sourceKey = computed(() => source.value ? JSON.stringify(source.value) : '')
const expired = computed(() => receivedAt.value !== null && now.value - receivedAt.value >= 10000)
const matches = computed(() => !!(session.value?.connected && source.value && sameGatewaySource(session.value.source, source.value)))
const confirmed = computed(() => matches.value && !expired.value)
const verdict = computed(() => loading.value ? '正在核验会话' : error.value ? '网关不可用，未确认会话' : !session.value ? '尚未确认会话'
  : expired.value ? '本次核验已过期，请刷新' : !session.value.connected ? '网关报告引擎未连接' : !source.value ? '等待当前真实来源，尚未核对'
  : matches.value ? '已核对当前真实会话' : '网关与当前车辆来源不一致，未确认')
let timer: ReturnType<typeof setInterval> | undefined
watch(sourceKey, (next, previous) => {
  // A newly arrived first source can confirm an initial observation. Once
  // a known source changes or disconnects, a fresh gateway GET is required.
  if (previous && next !== previous) observer.invalidate()
}, { flush: 'sync' })
onMounted(() => { void observer.refresh(); timer = setInterval(() => { now.value = performance.now() }, 500) })
onBeforeUnmount(() => { if (timer) clearInterval(timer); observer.dispose() })
</script>

<template>
  <AwPanel title="管理任务与仿真会话" subtitle="只读核对统一引擎网关，不创建运行或接管车辆">
    <div class="gateway-panel" data-testid="engine-gateway-panel" :data-confirmed="confirmed">
      <div class="gateway-actions"><strong data-testid="gateway-verdict">{{ verdict }}</strong><AwButton :loading="loading" :disabled="loading" data-testid="gateway-refresh" @click="observer.refresh">核验引擎会话</AwButton></div>
      <p v-if="error" class="gateway-error" role="alert" data-testid="gateway-error">{{ error }}</p>
      <dl v-if="session" data-testid="gateway-session">
        <dt>仿真引擎</dt><dd>CARLA · {{ session.connected ? '已连接' : '未连接' }}</dd>
        <dt>世界 ID</dt><dd data-testid="gateway-world">{{ session.source.worldId ?? '—' }}</dd>
        <dt>车辆 / 相机</dt><dd>{{ session.source.egoId ?? '—' }} / {{ session.source.cameraId ?? '—' }}</dd>
        <dt>网关实例</dt><dd>{{ session.gatewayId }}</dd>
        <dt>检测模型</dt><dd>{{ session.detector.model ?? '未提供' }}<template v-if="session.detector.inputWidth"> · {{ session.detector.inputWidth }} × {{ session.detector.inputHeight }}</template></dd>
        <dt>当前观察</dt><dd>{{ session.capabilities.observe ? '支持只读观察' : '暂不可观察' }} · {{ confirmed ? '来源相符' : '未确认来源' }}</dd>
        <dt>管理运行生命周期</dt><dd>{{ session.capabilities.runLifecycle ? '网关声明支持，尚待运行验证' : '尚未接通' }}</dd>
        <dt>20Hz 同步闭环</dt><dd>{{ session.capabilities.synchronousStep ? '网关声明支持同步步进，20Hz性能待实测' : '同步步进尚未接通，20Hz未验证' }}</dd>
        <dt>按运行原始数据归档</dt><dd>{{ session.capabilities.rawRecording ? '网关声明支持，完整性待运行验证' : '尚未接通' }}</dd>
      </dl>
      <p class="gateway-note">会话核验只确认来源和已声明能力。统一Run是否绑定、准备完成及执行，请以上方真实回执为准；演示Run或报告不能作为该车辆的真实测试记录。</p>
      <ul v-if="session?.limitations.length" class="gateway-note"><li v-for="limitation in session.limitations" :key="limitation">{{ limitation }}</li></ul>
      <div class="gateway-actions"><RouterLink to="/tasks">测试任务</RouterLink><RouterLink to="/scenario-editor">场景草稿编辑</RouterLink><RouterLink to="/demo-run-control">明确进入演示 Run 控制</RouterLink></div>
    </div>
  </AwPanel>
</template>

<style scoped>
.gateway-panel { display: flex; flex-direction: column; gap: 12px; }.gateway-actions { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; font-size: 13px; }.gateway-actions a { color: var(--aw-color-primary); text-decoration: none; }
dl { display: grid; grid-template-columns: 150px minmax(0, 1fr); gap: 10px 14px; font-size: 13px; }dt { color: var(--aw-color-text-secondary); }dd { margin: 0; overflow-wrap: anywhere; }.gateway-note { margin: 0; font-size: 12px; line-height: 1.8; color: var(--aw-color-text-secondary); }.gateway-error { color: var(--aw-color-danger); font-size: 13px; }
@media(max-width: 620px) { dl { grid-template-columns: 1fr; }dd { margin-bottom: 5px; } }
</style>
