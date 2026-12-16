<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { recordLabels, searchKeys, useCatalogue } from '../stores/catalogue'
import BenchIcon from './BenchIcon.vue'
import { sectionDestination } from './nav'

const route = useRoute()
const router = useRouter()
const catalogue = useCatalogue()
const open = ref(false)
const query = ref('')
const input = ref<HTMLInputElement>()
const host = ref<HTMLElement>()
const results = computed(() => searchKeys.map(key => {
  const term = query.value.trim().toLowerCase()
  const source = catalogue[key]
  const entries = (source.items ?? []).filter(row => !term || [row.name, row.detail, row.id].join(' ').toLowerCase().includes(term))
  return { key, entries: entries.slice(0, 8), loading: source.loading, error: source.error }
}))
function show() {
  if (open.value) return
  open.value = true
  if (route.name !== 'dashboard') catalogue.loadSearch()
}
function close() {
  if (!open.value) return
  open.value = false
  query.value = ''
  if (route.name !== 'dashboard') catalogue.clear()
}
function blur(event: FocusEvent) {
  if (!host.value?.contains(event.relatedTarget as Node | null)) close()
}
function destination(key: string, select?: string) {
  const target = sectionDestination(key, undefined)
  const base = typeof target === 'string' ? { path: target, query: {} as Record<string, string> } : target
  return select ? { path: base.path, query: { ...base.query, select } } : base
}
function firstMatch() {
  const result = results.value.find(r => r.entries.length)
  if (result) {
    void router.push(destination(result.key, result.entries[0].id))
    close()
  }
}
watch(() => route.fullPath, close)
defineExpose({ focus: () => input.value?.focus() })

</script>
<template>
  <div ref="host" class="picker" @focusout="blur" @keydown.esc.stop="close">
    <label class="search">
      <BenchIcon name="search" width="14" height="14" />
      <input ref="input" v-model="query" type="search" placeholder="搜索任务 / 场景 / 模型" aria-label="搜索任务 / 场景 / 模型"
        :aria-expanded="open" @focus="show" @click="show" @input="show" @keydown.enter.prevent="firstMatch" />
    </label>
    <div v-if="open" class="results" @mousedown.self.prevent>
      <section v-for="group in results" :key="group.key">
        <RouterLink class="heading" :to="destination(group.key)" @click="close">{{ recordLabels[group.key] }}列表 <span>查看全部 →</span></RouterLink>
        <p v-if="group.loading" role="status">读取中…</p>
        <p v-else-if="group.error" class="error" role="alert">{{ group.error }}</p>
        <p v-else-if="!group.entries.length">{{ query.trim() ? '没有匹配的记录' : '暂无记录' }}</p>
        <RouterLink v-for="row in group.entries" :key="row.id" class="result"
          :to="destination(group.key, row.id)" @click="close">
          <span>{{ row.name }}</span><small>{{ row.detail }}</small>
        </RouterLink>
      </section>
    </div>
  </div>
</template>
<style scoped>
.picker { position: relative; }
.search { display: flex; align-items: center; gap: 8px; border: 1px solid var(--bench-line); padding: 0 10px; color: var(--bench-muted); border-radius: 6px; background: var(--aw-color-panel); cursor: text; height: 34px; }
.search:focus-within { border-color: var(--aw-color-primary); }
.search input { background: none; border: none; outline: none; color: var(--aw-color-text-primary); width: 156px; font-size: 12px; }
.search input::placeholder { color: var(--bench-muted); }
.results { position: absolute; right: 0; z-index: 10; top: calc(100% + 6px); width: min(330px, 72vw); max-height: min(58vh, 540px); overflow: auto; background: var(--aw-color-panel); border: 1px solid var(--bench-edge); padding: 6px; border-radius: 8px; box-shadow: 0 14px 30px #0007; }
.results a { display: flex; align-items: center; justify-content: space-between; padding: 7px 10px; gap: 10px; font-size: 12px; color: inherit; border-radius: 4px; }
.results a:hover { background: #28322d; }
.results .heading { font-weight: 600; }
.heading span { color: var(--aw-color-primary); font-size: 11px; }
.result span, small { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
small { max-width: 42%; }
small, p { color: var(--bench-muted); }
p { font-size: 12px; padding: 0 10px; margin: 3px 0 7px; overflow-wrap: anywhere; }
p.error { color: var(--aw-color-danger); }
section + section { border-top: 1px solid var(--bench-line); }
</style>
