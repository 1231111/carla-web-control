<script setup lang="ts">
import { computed } from 'vue'
import { CONTENT_JOB_LABELS, CONTENT_STATE_LABELS, activeContentJob, contentJobActive, type ModelingCarlaContent } from './modelingCarla'
import type { ModelingAssetRef } from './modeling'
const props = defineProps<{ reference: ModelingAssetRef; content: ModelingCarlaContent | null; loading: boolean;
  error: string; readonly: boolean; blocked: boolean; pending: boolean; unknown: boolean }>()
const emit = defineEmits<{ refresh: []; build: []; verify: []; cancel: [] }>()
const active = computed(() => activeContentJob(props.content))
const checks = computed(() => props.content?.checks ?? [])
const evidence = computed(() => props.content?.nativeBinding ? JSON.stringify(props.content.nativeBinding, null, 2) : '')
</script>
<template>
  <section class="carla-content" aria-label="CARLA 内容包与原生验收" :aria-busy="loading || pending">
    <h2>CARLA 内容包与原生验收</h2>
    <p class="identity">平台资产 {{ reference.assetId }} · v{{ reference.version }}<br/>目标 CARLA 1.0 · Win64</p>
    <p class="state" role="status">{{ loading ? '正在独立读取当前版本接入条件…' : content ? CONTENT_STATE_LABELS[content.state] : '尚未核对接入条件' }}</p>
    <p v-if="readonly" class="note">当前账号只读，可核对接入条件与已有验收回执。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="content && !content.writePreconditions" class="note warn">接入写入尚未确认当前草稿修订与平台资产摘要前置条件，构建和原生写入保持禁用。</p>
    <ul v-if="checks.length" class="checks"><li v-for="check in checks" :key="check.code" :class="{ failed: !check.passed }">
      <span>{{ check.passed ? '✓' : '未通过' }}</span> {{ check.detail }}
    </li></ul>
    <p v-else-if="content" class="note">服务端尚未给出具体条件，当前不能构建或验收。</p>
    <template v-if="active">
      <p class="note">{{ CONTENT_JOB_LABELS[active.status] }} · {{ active.phase || '等待服务端阶段回读' }}</p>
      <p v-if="active.error" class="error">{{ active.error }}</p>
      <ul class="checks"><li v-for="check in active.checks" :key="check.code" :class="{failed:!check.passed}">{{ check.passed ? '✓' : '未通过' }} {{ check.detail }}</li></ul>
    </template>
    <button type="button" :disabled="loading || pending" @click="emit('refresh')">只读核对接入状态</button>
    <button type="button" :disabled="readonly || blocked || loading || pending || unknown || !content?.writePreconditions || content?.state !== 'ready_to_build' || !checks.length || checks.some(check=>!check.passed)" @click="emit('build')">构建 CARLA 内容包</button>
    <button type="button" :disabled="readonly || blocked || loading || pending || unknown || !content?.writePreconditions || content?.state !== 'built' || !content.nativeVerifyAvailable || !checks.length || checks.some(check=>!check.passed)" @click="emit('verify')">执行受控 CARLA 原生验收</button>
    <button v-if="contentJobActive(active) && active?.cancelSupported" type="button" :disabled="readonly || blocked || loading || pending || unknown" @click="emit('cancel')">取消当前接入作业</button>
    <p v-if="content?.state === 'built' && !content.nativeVerifyAvailable" class="note warn">唯一 simulation-runtime 原生验收适配器尚未就绪，禁止从页面直接操作 CARLA。</p>
    <p v-if="unknown || content?.state === 'unknown'" class="note warn">上次操作结果尚未确认。请只读核对原操作，禁止重新提交。</p>
    <p v-if="content?.state === 'verified'" class="verified">当前精确版本已取得原生验收回执。生产验收仍待完成。</p>
    <p v-else class="note">内容包构建与 CARLA 原生验收分别记录；只有实际挂载、蓝图、生成和控制回读完成后，才显示原生验收通过。</p>
    <details v-if="evidence"><summary>核对原生验收回执</summary><pre>{{ evidence }}</pre></details>
  </section>
</template>
<style scoped>
.carla-content{display:flex;flex-direction:column;gap:9px;padding-top:8px;border-top:1px solid #334155}.carla-content h2{font-size:14px;color:#94a3b8;margin:8px 0 0}.identity,.note,.state{font-size:12px;line-height:1.7;color:#94a3b8;margin:0;overflow-wrap:anywhere}.state{color:#cbd5e1}.checks{list-style:none;padding:0;margin:0;font-size:12px;line-height:1.7;color:#86efac}.checks li{padding:3px 0;overflow-wrap:anywhere}.checks .failed,.warn{color:#fbbf24}.error{color:#fca5a5;font-size:12px;line-height:1.6;margin:0;overflow-wrap:anywhere}.verified{color:#86efac;font-size:12px;line-height:1.7;margin:0}button{background:#1e293b;color:#f8fafc;border:1px solid #334155;border-radius:6px;padding:8px 12px;cursor:pointer}button:disabled{opacity:.45;cursor:not-allowed}details{font-size:12px;color:#94a3b8}summary{cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:11px;max-height:260px;overflow:auto}
</style>
