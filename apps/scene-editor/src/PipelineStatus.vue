<script setup lang="ts">
import { onMounted, ref } from 'vue'
const route = ref<any[]>([])
const error = ref('')
onMounted(async () => {
  try {
    const r = await fetch('/api/v1/scene-editor/contract')
    if (!r.ok) throw new Error(String(r.status))
    route.value = (await r.json()).route || []
  } catch { error.value = '编辑服务未连接，管线状态未接入显示' }
})
const labels: Record<string, string> = { edit: '编辑', generate: '生成', validate: '校验', execute: '执行', 'road-edit': '道路编辑' }
</script>
<template>
  <main style="font-family:system-ui;padding:32px;max-width:960px;margin:auto">
    <h1>场景编辑独立模块 · B 产品化线路</h1>
    <p>自研画布编辑 → 生成 1.0 标准文件 → esmini 校验 → ScenarioRunner 执行。未配置的阶段明确未接入，不伪造通过。</p>
    <p v-if="error" style="color:#d97706">{{ error }}</p>
    <div v-for="s in route" :key="s.stage"
      style="border:1px solid #ddd;border-radius:12px;padding:16px;margin:12px 0">
      <b>{{ labels[s.stage] || s.stage }} · {{ s.tool }}</b>
      <span style="float:right">{{ s.status }}</span>
      <div>许可证 {{ s.license }} · 产出 {{ s.output }}</div>
      <div style="color:#666">{{ s.note }}</div>
    </div>
  </main>
</template>
