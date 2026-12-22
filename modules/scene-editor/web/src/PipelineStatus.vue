<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { editorJsonRequest } from './editorHttp'
const route = ref<any[]>([])
const error = ref('')
const controller=new AbortController()
onMounted(async () => {
  try {
    const {response,envelope}=await editorJsonRequest('/api/v1/scene-editor/contract',{timeoutMs:15000,maxBytes:65536,signal:controller.signal})
    const body=envelope as any
    if(!response.ok||body?.contract!=='aw-hil.scene-editor/1'||!Array.isArray(body.route)||body.route.length>16)throw new Error('契约回执无效')
    if(!controller.signal.aborted)route.value=body.route
  } catch { error.value = '编辑服务未连接，管线状态未接入显示' }
})
onBeforeUnmount(()=>controller.abort())
const labels: Record<string, string> = { edit: '编辑', generate: '生成', validate: '校验', execute: '执行', 'road-edit': '道路编辑' }
const statuses:Record<string,string>={implemented:'软件已实现', 'env-gated':'按工具配置核验', 'not-integrated':'未接入'}
</script>
<template>
  <main style="font-family:system-ui;padding:32px;max-width:960px;margin:auto">
    <h1>兼容管线说明</h1>
    <p>本页保留旧管线契约说明，不表示当前场景已导出或运行。新版制作、精确版本导出和离线校验从场景编排页进入；正式运行须经过主平台任务冻结和唯一运行时。</p>
    <nav><a href="/compose">返回新版场景编排</a> · <a href="/tools">查看工具真实状态</a> · <a href="/roads">进入六模板道路制作</a></nav>
    <p v-if="error" style="color:#d97706">{{ error }}</p>
    <div v-for="s in route" :key="s.stage"
      style="border:1px solid #ddd;border-radius:12px;padding:16px;margin:12px 0">
      <b>{{ labels[s.stage] || s.stage }} · {{ s.tool }}</b>
      <span style="float:right">{{ statuses[s.status]||'状态未识别' }}</span>
      <div>许可证 {{ s.license }} · 产出 {{ s.output }}</div>
      <div style="color:#666">{{ s.note }}</div>
    </div>
  </main>
</template>
