<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { sceneEditorExternalUrl } from '../sceneEditorEntry'

const route = useRoute()
const configured = import.meta.env.VITE_SCENE_EDITOR_URL as string | undefined
const target = computed(() => sceneEditorExternalUrl(configured, route.query, route.hash))
</script>

<template>
  <main class="editor-entry" data-testid="scene-editor-entry">
    <section aria-labelledby="editor-entry-title">
      <p class="eyebrow">独立场景编辑服务</p>
      <h1 id="editor-entry-title">{{ target ? '正在打开场景编辑器' : configured ? '场景编辑地址配置无效' : '场景编辑服务尚未配置' }}</h1>
      <p v-if="!target">请启动独立场景编辑服务，并在主平台部署配置中设置编辑器地址。此入口不会使用旧工作站替代新版编辑器。</p>
      <p v-else>编辑器由独立服务提供。如果无法打开，请检查该服务是否启动以及部署地址是否可达。</p>
      <p v-if="!target" class="configuration">部署配置：VITE_SCENE_EDITOR_URL，填写独立服务的 HTTP(S) 地址或 /compose 完整地址。</p>
      <nav>
        <a v-if="target" :href="target" class="primary">打开独立场景编辑器</a>
        <RouterLink to="/scene-assets?source=scenario">返回场景与资产中心</RouterLink>
        <RouterLink to="/">返回主平台</RouterLink>
      </nav>
    </section>
  </main>
</template>

<style scoped>
.editor-entry{min-height:100vh;display:grid;place-items:center;padding:32px;background:#0b1120;color:#f8fafc;box-sizing:border-box}
section{max-width:660px;width:100%;line-height:1.8}h1{font-size:26px;margin:8px 0 16px}.eyebrow{color:#38bdf8;font-size:13px;letter-spacing:.1em}
p{color:#94a3b8}.configuration{font-size:13px;overflow-wrap:anywhere}nav{display:flex;gap:20px;align-items:center;flex-wrap:wrap;margin-top:28px}a{color:#93c5fd;text-decoration:none}.primary{padding:8px 16px;background:#2563eb;color:white;border-radius:6px}
</style>
