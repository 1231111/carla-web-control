<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '../api/index'
import { useAppStore } from '../../../app/stores/app'
import { AwButton } from '../../../shared/components'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { useOpenDriveLoad } from '../../live-engine/services/useOpenDriveLoad'
import xml from '../models/test-pad.xodr?raw'

const props = defineProps<{ locked?: boolean }>()
const emit = defineEmits<{ busy: [value: boolean]; loaded: [] }>()
const app = useAppStore()
const live = useLiveEngineStore()
const sha256 = '956790bf351dd7c6266436371579c42dc8ae6cdba158f6ae86c351de21808914'
const source = { id: sha256, format: 'OpenDRIVE', fileName: 'test-pad.xodr' } as const
const message = ref(''), error = ref(''), confirmed = ref('')
const world = computed(() => live.sensorFeed?.session?.world_id ?? live.status?.sensor_session?.world_id
  ?? live.status?.world_id ?? live.status?.camera_geometry?.world_id ?? live.status?.connection_health?.world_id)
const reason = computed(() => {
  if (!live.connected || !world.value) return '等待 CARLA 世界身份'
  if (live.status?.safety?.emergency_stop) return '安全停车锁已触发'
  if (live.status?.autopilot_enabled || live.status?.ai_loop?.enabled) return '请先停止当前自动驾驶或算法控制'
  if (!app.runState) return '等待核对当前 Run 状态'
  if (!['idle', 'STOPPED', 'FAILED', 'COMPLETED'].includes(app.runState)) return '请先结束当前 Run 并释放租约'
  if (props.locked) return '当前操作尚未结束'
  return ''
})

async function prepare(signal: AbortSignal) {
  const text = xml.replace(/\r\n?/g, '\n')
  const bytes = new TextEncoder().encode(text)
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  if (Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('') !== sha256) {
    throw new Error('内置试验场摘要校验失败，未请求切换世界。')
  }
  if (signal.aborted || reason.value) return
  const file = new File([text], source.fileName, { type: 'application/xml' })
  const saved = await api.importStandardSceneFile(file, signal)
  if (saved?.id !== sha256 || saved.format !== source.format || saved.bytes !== bytes.length) {
    throw new Error('已保存路网的格式、长度或摘要不符，未请求切换世界。')
  }
}

const { pending, mapLocked, loadingMap, checking, loadMap, checkMapManually } = useOpenDriveLoad({
  worldId: () => world.value, locked: () => !!reason.value, message, error,
  exactSource: { sha256, prepare },
  changed(value) {
    confirmed.value = value.worldId
    message.value = ''
    void live.refresh()
    emit('loaded')
  },
})
watch(mapLocked, busy => emit('busy', busy), { immediate: true })
</script>

<template>
  <div class="pad" data-testid="brake-pad">
    <AwButton v-if="!pending" size="small" :disabled="mapLocked || !!reason" data-testid="brake-pad-load"
      @click="loadMap(source)">{{ loadingMap ? '正在准备试验场…' : '加载制动试验场' }}</AwButton>
    <template v-else>
      <AwButton size="small" data-testid="brake-pad-reconcile" :disabled="loadingMap || checking" @click="checkMapManually">只读核对试验场</AwButton>
      <span>加载请求 {{ pending.requestId }}</span>
    </template>
    <span v-if="error" role="alert">{{ error }}</span>
    <span v-else-if="message" role="status">{{ message }}</span>
    <span v-else-if="confirmed && !pending && confirmed === world" role="status">已核验试验场 {{ confirmed }}。<template v-if="!live.status?.ego">请在本页驾驶视口选择 Model 3 并创建自车。</template></span>
    <span v-else-if="confirmed && !pending && !live.status?.ego" role="status">已收到试验场回执，请核对世界 {{ confirmed }} 后在本页驾驶视口创建 Model 3。</span>
    <span v-else-if="!pending">{{ reason || '1,200 m 平直路面 · 确认后替换当前世界和车辆' }}</span>
  </div>
</template>

<style scoped>
.pad { display: flex; gap: 6px 12px; align-items: center; flex-wrap: wrap; font-size: 12px; color: var(--aw-color-text-secondary); }
.pad span { overflow-wrap: anywhere; }
.pad [role="alert"] { color: var(--aw-color-danger); }
.pad [role="status"] { color: var(--aw-color-primary); }
</style>
