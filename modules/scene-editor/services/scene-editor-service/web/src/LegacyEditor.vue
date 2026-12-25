<script setup lang="ts">
import { legacyEditorUrl } from './legacyEditor'

const target = legacyEditorUrl(import.meta.env.VITE_PLATFORM_WEB_URL, window.location)
</script>

<template>
  <main aria-labelledby="legacy-title">
    <h1 id="legacy-title">旧版场景编辑器</h1>
    <template v-if="target">
      <p>旧版编辑器由主平台提供。请在主平台打开已保存的场景。</p>
      <p>如果主平台无法访问，请检查网络或联系管理员。返回本页可继续使用三维画布。</p>
      <a class="open" :href="target" rel="noreferrer">打开旧版场景编辑器</a>
    </template>
    <p v-else role="alert">主平台地址未配置或无效，无法打开旧版场景编辑器。请联系管理员检查 VITE_PLATFORM_WEB_URL。</p>
    <RouterLink to="/">返回三维画布</RouterLink>
  </main>
</template>

<style scoped>
main { max-width: 36rem; margin: 10vh auto; padding: 1.5rem; line-height: 1.7;
  font-family: system-ui, sans-serif; overflow-wrap: anywhere; }
h1 { font-size: 1.5rem; }
a { display: inline-block; margin-top: 1rem; color: inherit; }
.open { margin-right: 1.5rem; padding: .5rem 1rem; border-radius: .5rem;
  background: #0d7a43; color: white; text-decoration: none; }
</style>
