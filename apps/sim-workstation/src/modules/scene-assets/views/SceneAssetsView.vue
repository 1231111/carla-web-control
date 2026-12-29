<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { sceneAssetsApi } from '../api/index'
import type { AssetCatalog, AssetCatalogItem, AssetReference, AssetResolution, AssetSource, AssetVersion } from '../contracts/index'
import { filteredItems, kindLabels, recordSummary, referenceTitle, sourceLabels, statusLabels } from '../models/catalog'
import ScenarioMetadataForm from './ScenarioMetadataForm.vue'
import ResourceRecordActions from './ResourceRecordActions.vue'
import ResourceRegistrationForm from './ResourceRegistrationForm.vue'
import ScenePreparation from './ScenePreparation.vue'
import type { ResourceType } from '../../resource-library/contracts/index'

const route = useRoute(), router = useRouter()
const page = shallowRef<AssetCatalog>(), selected = shallowRef<AssetCatalogItem>()
const detail = shallowRef<AssetResolution>(), exactVersion = ref<AssetVersion>()
const loading = ref(false), resolving = ref(false), error = ref(''), detailError = ref(''), search = ref('')
const dialog = ref<HTMLElement>()
const registrationDialog = ref<HTMLElement>()
const registration = ref<'create' | 'import'>(), writing = ref(false)
const stopNavigationGuard = router.beforeEach(() => !writing.value)
let returnFocus: HTMLElement | undefined
let selectionGeneration = 0
let listing: AbortController | undefined, reading: AbortController | undefined
const validSource = (value: unknown): value is AssetSource => typeof value === 'string' && Object.prototype.hasOwnProperty.call(sourceLabels, value)
const source = computed(() => validSource(route.query.source) ? route.query.source : '')
const kind = computed(() => typeof route.query.kind === 'string' ? route.query.kind : '')
const offset = computed(() => typeof route.query.offset === 'string' && /^\d{1,8}$/.test(route.query.offset) ? Number(route.query.offset) : 0)
const sourceId = computed(() => typeof route.query.select === 'string' ? route.query.select : '')
const resourceType = computed<ResourceType | undefined>(() => ['vehicle', 'sensor', 'environment'].includes(kind.value)
  ? kind.value as ResourceType : undefined)
const routeError = computed(() => {
  const query = route.query
  if (query.source !== undefined && !validSource(query.source)) return '档案来源无效；请重新选择来源。'
  if (query.kind !== undefined && (typeof query.kind !== 'string' || !query.kind.trim())) return '档案类型无效；请重新选择类型。'
  if (query.select !== undefined && (!source.value || typeof query.select !== 'string' || !query.select.trim())) return '原件身份缺少唯一来源或编号；未打开其他记录。'
  if (query.version !== undefined && (!sourceId.value || typeof query.version !== 'string' || !query.version.trim())) return '精确版本缺少唯一原件身份；未使用当前版本替代。'
  if (query.offset !== undefined && (typeof query.offset !== 'string' || !/^\d{1,8}$/.test(query.offset))) return '目录页码无效；请重新筛选。'
  return ''
})
const rows = computed(() => filteredItems(page.value?.items ?? [], search.value))
const kinds = computed(() => [...new Set([kind.value, ...(page.value?.items ?? []).map(item => item.kind)])].filter(Boolean))
const summary = computed(() => detail.value ? recordSummary(detail.value) : [])
const identity = computed(() => selected.value && exactVersion.value !== undefined
  ? referenceTitle({ ...selected.value, version: exactVersion.value }) : '')
const nativeScene = computed(() => detail.value?.record.snapshotSchemaVersion === 'carla-native-bind-existing/1.0'
  || (detail.value?.record.snapshot as Record<string, unknown> | undefined)?.schemaVersion === 'carla-native-bind-existing/1.0')
const editor = computed(() => {
  if (!detail.value) return undefined
  const { source, id, version } = detail.value
  if (source === 'scenario' && !nativeScene.value) return { path: '/scenario-editor', query: { scenarioId: id, versionId: String(version) } }
  if (source === 'actor-asset') return { path: '/scenario-editor', query: { editorPage: 'assets', assetId: id, version: String(version) } }
  return undefined
})
const workstation = computed(() => {
  if (!detail.value) return undefined
  if (selected.value?.status === 'archived') return undefined
  if (['scenario', 'resource'].includes(detail.value.source)) return { path: '/', query: { panel: 'control' } }
  return undefined
})
function closeDetail() {
  if (writing.value) return
  selectionGeneration++
  reading?.abort(); detail.value = selected.value = undefined; detailError.value = ''; resolving.value = false
  if (returnFocus?.isConnected) returnFocus.focus()
  returnFocus = undefined
}
function trapFocus(event: KeyboardEvent) {
  const target = registration.value ? registrationDialog.value : dialog.value
  if (event.key !== 'Tab' || !target) return
  const elements = [...target.querySelectorAll<HTMLElement>('a[href],button:not(:disabled),input:not(:disabled),textarea:not(:disabled),select:not(:disabled),summary')]
  const first = elements[0], last = elements[elements.length - 1]
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
}
async function load() {
  if (writing.value) return
  listing?.abort(); closeDetail()
  const owner = listing = new AbortController()
  loading.value = true; error.value = ''; page.value = undefined
  if (routeError.value) { error.value = routeError.value; loading.value = false; return }
  try {
    const query = { source: source.value || undefined, kind: kind.value || undefined,
      ...(source.value && sourceId.value ? { id: sourceId.value } : {}), offset: offset.value, limit: 50 }
    const result = await sceneAssetsApi.catalog(query, owner.signal)
    if (owner.signal.aborted) return
    page.value = result
    if (sourceId.value) {
      const item = result.items.find(row => row.source === source.value && row.id === sourceId.value)
      if (item) await open(item, true)
      else error.value = '未找到原链接指定的档案；未打开其他记录。'
    }
  } catch (cause) { if (!owner.signal.aborted) error.value = cause instanceof Error ? cause.message : '档案目录读取失败' }
  finally { if (!owner.signal.aborted) loading.value = false }
}
async function resolve(reference: AssetReference) {
  reading?.abort()
  const owner = reading = new AbortController()
  resolving.value = true; detail.value = undefined; detailError.value = ''
  try {
    const result = await sceneAssetsApi.resolve(reference, owner.signal)
    if (!owner.signal.aborted) detail.value = result
  } catch (cause) { if (!owner.signal.aborted) detailError.value = cause instanceof Error ? cause.message : '精确版本读取失败' }
  finally { if (!owner.signal.aborted) resolving.value = false }
}
async function open(item: AssetCatalogItem, fromLink = false) {
  if (writing.value) return
  const generation = ++selectionGeneration
  reading?.abort(); detail.value = undefined; detailError.value = ''; resolving.value = false
  if (!selected.value && document.activeElement instanceof HTMLElement) returnFocus = document.activeElement
  selected.value = item
  const incoming = fromLink ? route.query.version : undefined
  exactVersion.value = typeof incoming === 'string'
    ? item.versions.find(version => String(version) === incoming) : item.version
  await nextTick()
  if (generation !== selectionGeneration) return
  dialog.value?.querySelector<HTMLButtonElement>('button')?.focus()
  if (exactVersion.value === undefined) { detail.value = undefined; detailError.value = '原链接指定的精确版本不存在，未使用当前版本替代。'; return }
  await resolve({ source: item.source, id: item.id, version: exactVersion.value })
}
function selectVersion(event: Event) {
  if (writing.value) return
  const index = Number((event.target as HTMLSelectElement).value), item = selected.value
  if (!item || !Number.isSafeInteger(index) || item.versions[index] === undefined) return
  selectionGeneration++
  exactVersion.value = item.versions[index]
  void resolve({ source: item.source, id: item.id, version: exactVersion.value })
}
function filter(name: 'source' | 'kind', event: Event) {
  const value = (event.target as HTMLSelectElement).value
  const query = { ...route.query, [name]: value || undefined, offset: undefined, select: undefined, version: undefined }
  if (name === 'source') query.kind = undefined
  void router.replace({ query, hash: route.hash })
}
function paginate(next: number) { void router.replace({ query: { ...route.query, offset: next || undefined }, hash: route.hash }) }
async function openRegistration(mode: 'create' | 'import') {
  if (writing.value) return
  closeDetail(); registration.value = mode
  await nextTick(); registrationDialog.value?.querySelector<HTMLButtonElement>('button')?.focus()
}
async function saved() { await nextTick(); registration.value = undefined; await load() }
watch([() => route.query.source, () => route.query.kind, () => route.query.offset,
  () => route.query.select, () => route.query.version], () => { void load() }, { immediate: true })
onBeforeUnmount(() => { stopNavigationGuard(); listing?.abort(); reading?.abort() })
</script>

<template>
  <main class="scene-assets" aria-label="场景与资产中心" data-testid="scene-assets-center">
    <section class="catalogue-surface">
      <div class="catalogue-intro"><div><p class="eyebrow">场景与资产中心</p><h1>准备测试场景</h1>
        <p>选择已有的精确考题，或进入场景制作完成道路、参与者、环境与剧本，再发布供测试使用。</p></div>
        <nav aria-label="场景资产制作"><RouterLink data-testid="make-scene" to="/scenario-editor" class="primary">编排场景</RouterLink>
          <RouterLink data-testid="make-road" :to="{ path: '/scenario-editor', query: { editorPage: 'roads' } }">制作道路</RouterLink>
          <RouterLink :to="{ path: '/scenario-editor', query: { editorPage: 'assets' } }">管理模型资产</RouterLink>
          <RouterLink :to="{ path: '/scenario-editor', query: { editorPage: 'modeling' } }">制作模型</RouterLink></nav>
      </div>
      <ol class="preparation-flow" aria-label="准备测试场景流程">
        <li>选已有题：在下方筛选来源，打开并核对精确版本。</li>
        <li>制新题：从「编排场景」进入独立制作页；可制作道路、登记资产并编排剧本。</li>
        <li>在制作页「保存并读回」，核对内容后「发布不可变版本」；回到这里刷新档案。</li>
        <li>检查所选发布版本的正式资格，再进入考试核对同一版本与被测对象。</li>
      </ol>
      <div class="filters"><label>来源<select aria-label="档案来源" :value="source" :disabled="writing" @change="filter('source', $event)"><option value="">全部来源</option>
          <option v-for="(label, value) in sourceLabels" :key="value" :value="value">{{ label }}</option></select></label>
        <label>类型<select aria-label="档案类型" :value="kind" :disabled="writing" @change="filter('kind', $event)"><option value="">全部类型</option>
          <option v-for="value in kinds" :key="value" :value="value">{{ kindLabels[value] ?? '其他档案' }}</option></select></label>
        <label class="search">名称或编号<input v-model="search" aria-label="搜索当前页档案" placeholder="搜索当前页档案" type="search" /></label>
        <button type="button" :disabled="loading || writing" @click="load">{{ loading ? '读取中…' : '刷新档案' }}</button>
        <button type="button" :disabled="writing" data-testid="new-resource" @click="openRegistration('create')">新建资源档案</button>
        <button type="button" :disabled="writing" data-testid="import-resource" @click="openRegistration('import')">导入资源 JSON</button>
      </div>
      <p class="boundary">配置保存不代表引擎已生效；模型发布、质量审核与正式运行资格分别核验。</p>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <p v-else-if="loading" role="status" class="empty">正在核对各来源档案…</p>
      <p v-else-if="!rows.length" data-testid="catalog-empty" class="empty">{{ search ? '当前页没有匹配档案，可清除搜索或切换来源。' : '当前筛选尚无档案。可从上方进入制作，不生成示例数据。' }}</p>
      <div v-else class="catalogue-scroll"><table><thead><tr><th>档案名称</th><th>类型</th><th>来源</th><th>版本</th><th>档案状态</th><th></th></tr></thead>
        <tbody><tr v-for="item in rows" :key="`${item.source}:${item.id}`" data-testid="catalog-row" tabindex="0"
          :title="referenceTitle(item)" @click="open(item)" @keydown.enter="open(item)">
          <td><strong>{{ item.name }}</strong><small>正式执行须另行预检</small></td><td>{{ kindLabels[item.kind] ?? '其他档案' }}</td>
          <td>{{ sourceLabels[item.source] }}</td><td :title="String(item.version)">{{ typeof item.version === 'number' ? '第 ' + item.version + ' 版' : '精确发布版本' }}</td>
          <td>{{ statusLabels[item.status] ?? '状态以原件为准' }}</td><td><span class="open-label">查看版本 ↗</span></td>
        </tr></tbody></table></div>
      <footer v-if="page" class="pagination"><span>当前页 {{ rows.length }} 项 · 共 {{ page.total }} 项；搜索仅作用于当前页</span>
        <button :disabled="loading || offset === 0" @click="paginate(Math.max(0, offset - page.limit))">上一页</button>
        <button :disabled="loading || !page.hasMore" @click="paginate(offset + page.limit)">下一页</button></footer>
    </section>
    <div v-if="selected" class="detail-overlay" @click.self="closeDetail">
      <section ref="dialog" class="reference-detail" data-testid="reference-detail" role="dialog" aria-modal="true" :aria-label="selected.name" @keydown.esc="closeDetail" @keydown="trapFocus">
        <div class="detail-heading"><div><p class="eyebrow">精确版本档案</p><h2>{{ selected.name }}</h2></div><button aria-label="关闭档案详情" :disabled="writing" @click="closeDetail">关闭</button></div>
        <span class="reference-identity" data-testid="reference-identity" :title="identity">{{ sourceLabels[selected.source] }} · 原件身份</span>
        <label class="version-picker">查看版本<select aria-label="选择精确版本" :disabled="writing" :value="selected.versions.findIndex(value => value === exactVersion)" @change="selectVersion">
          <option v-if="exactVersion === undefined" :value="-1" disabled>所指定版本不存在</option>
          <option v-for="(version, index) in selected.versions" :key="String(version)" :value="index" :title="String(version)">{{ typeof version === 'number' ? '第 ' + version + ' 版' : '发布版本 ' + (index + 1) }}</option>
        </select></label>
        <p v-if="resolving" role="status">正在读取所选原始版本…</p><p v-if="detailError" class="error" role="alert">{{ detailError }}</p>
        <template v-if="detail"><dl><template v-for="row in summary" :key="row.label"><dt>{{ row.label }}</dt><dd>{{ row.value }}</dd></template></dl>
          <ScenePreparation :key="identity" :detail="detail" :archived="selected.status === 'archived'" />
          <p class="boundary">这里只核对档案。任务配置、冻结和 Run 启动分开完成；未验证资产仍会被运行预检阻断。</p>
          <p v-if="workstation" class="boundary">进入工作站后，请手动选择并核对本档案版本；当前入口不会自动绑定所选版本。</p>
          <p v-if="selected.status === 'archived'" class="boundary">已归档场景不进入测试；返回当前版本管理状态后再配置任务。</p>
          <p v-if="nativeScene" class="boundary">原生场景记录真实世界约束，不进入草稿编辑器。</p>
          <p v-if="editor && selected.source === 'scenario'" class="boundary">已发布版本在制作页按历史版本只读核对；需要修改时，请使用制作页的另存或重开草稿流程。</p>
          <nav class="next-actions" aria-label="档案下一步"><RouterLink v-if="editor" data-testid="reference-editor" :to="editor">{{ selected.source === 'scenario' ? '只读核对制作版本' : '进入资产制作' }}</RouterLink>
            <RouterLink v-if="workstation" data-testid="reference-workstation" :to="workstation" class="primary">进入工作站手动配置</RouterLink></nav>
          <details><summary>技术原件 · 只读</summary><p :title="identity">{{ identity }}</p><pre>{{ JSON.stringify(detail.record, null, 2) }}</pre></details>
          <ScenarioMetadataForm v-if="detail.source === 'scenario'" :key="identity" :reference="detail" @busy="writing = $event" @saved="saved" />
          <ResourceRecordActions v-if="detail.source === 'resource'" :key="identity" :reference="detail" @busy="writing = $event" @saved="saved" @deleted="saved" />
        </template>
      </section>
    </div>
    <div v-if="registration" class="detail-overlay" @click.self="!writing && (registration = undefined)">
      <section ref="registrationDialog" class="reference-detail" role="dialog" aria-modal="true" aria-label="资源档案登记" @keydown.esc="!writing && (registration = undefined)" @keydown="trapFocus">
        <div class="detail-heading"><h2>{{ registration === 'create' ? '新建资源档案' : '导入资源档案' }}</h2><button :disabled="writing" aria-label="关闭资源登记" @click="registration = undefined">关闭</button></div>
        <ResourceRegistrationForm :mode="registration" :resource-type="resourceType" @busy="writing = $event" @saved="saved" />
      </section>
    </div>
  </main>
</template>

<style scoped>
.scene-assets{min-width:0;min-height:0;flex:1;padding:20px 22px 30px;overflow:auto;color:var(--aw-color-text-primary);background:transparent}
.catalogue-surface{min-width:0;border:0;border-radius:20px;background:var(--glass-bg-strong,rgba(15,27,24,.86));backdrop-filter:blur(22px) saturate(1.25);box-shadow:var(--glass-highlight),0 18px 48px rgb(0 0 0 / 15%);overflow:hidden}
.preparation-flow{margin:0;padding:0 24px 20px 42px;color:var(--aw-color-text-secondary);font-size:12px;line-height:1.9}
.catalogue-intro{display:flex;gap:20px;align-items:flex-start;justify-content:space-between;padding:24px 24px 18px}.eyebrow{margin:0 0 8px;color:var(--aw-color-primary);font-size:11px;letter-spacing:.14em}h1,h2{margin:0;font-size:21px;font-weight:620;letter-spacing:.01em}.catalogue-intro p:last-child{font-size:12px;color:var(--aw-color-text-secondary);margin:10px 0 0;line-height:1.8}nav{display:flex;gap:8px;flex-wrap:wrap;align-items:center}a,button{font:inherit;font-size:12px;text-decoration:none;border:0;border-radius:10px;background:rgb(123 160 144 / 5%);color:var(--aw-color-text-primary);padding:8px 12px;cursor:pointer}a:hover,button:hover{background:rgb(89 175 131 / 12%)}.primary{color:var(--aw-color-primary);background:rgb(53 208 127 / 9%)}button:disabled{opacity:.4;cursor:default}
.filters{display:flex;gap:12px;padding:0 24px 16px;align-items:flex-end;flex-wrap:wrap}label{display:grid;gap:6px;font-size:11px;color:var(--aw-color-text-secondary)}input,select{font:inherit;font-size:12px;color:var(--aw-color-text-primary);background:var(--glass-bg-strong);border:0;border-radius:9px;padding:8px 10px;min-width:130px}.search{flex:1;min-width:200px}.boundary{color:var(--aw-color-text-secondary);font-size:11.5px;line-height:1.8;margin:0;padding:0 24px 16px}.error{color:#f5b987;margin:0;padding:16px 24px}.empty{padding:52px 24px;color:var(--aw-color-text-secondary);font-size:13px}.catalogue-scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:12px;text-align:left}th{font-size:10.5px;font-weight:500;letter-spacing:.05em;color:var(--aw-color-text-secondary);background:rgb(150 180 162 / 3%);padding:11px 20px}td{padding:16px 20px;max-width:310px}td strong{font-weight:550}td small{display:block;font-size:10.5px;color:var(--aw-color-text-secondary);margin-top:7px}tbody tr{cursor:pointer}tbody tr:hover,tbody tr:focus-visible{background:rgb(76 159 114 / 7%);outline:2px solid rgb(133 168 153 / 50%);outline-offset:-2px}.open-label{color:var(--aw-color-primary);white-space:nowrap}.pagination{display:flex;gap:8px;align-items:center;padding:16px 24px;font-size:11px;color:var(--aw-color-text-secondary)}.pagination span{margin-right:auto}
.detail-overlay{position:fixed;inset:0;z-index:1100;display:grid;place-items:center;padding:24px;background:rgb(0 9 5 / 48%);backdrop-filter:blur(8px)}.reference-detail{width:min(760px,100%);max-height:85vh;overflow:auto;border:0;border-radius:22px;padding:24px;background:var(--glass-bg-strong);box-shadow:0 32px 100px rgb(0 0 0 / 45%)}.detail-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:18px}.reference-identity{display:inline-block;margin:16px 0;color:var(--aw-color-text-secondary);font-size:11px;cursor:help}.version-picker{max-width:250px}.reference-detail dl{display:grid;grid-template-columns:90px 1fr;gap:14px;font-size:12px;line-height:1.8;margin:24px 0}.reference-detail dt{color:var(--aw-color-text-secondary)}.reference-detail dd{margin:0;overflow-wrap:anywhere}.reference-detail .boundary{padding:0}.next-actions{margin:20px 0}details{padding-top:18px;font-size:11px;color:var(--aw-color-text-secondary)}summary{cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:10.5px;line-height:1.7;max-height:260px;overflow:auto}
@media(max-width:900px){.scene-assets{padding:12px 10px}.catalogue-intro{display:grid;padding:20px 16px}.filters{padding-inline:16px}.boundary{padding-inline:16px}th,td{padding-inline:14px}.pagination{flex-wrap:wrap;padding-inline:16px}.pagination span{width:100%}.detail-overlay{padding:10px}.reference-detail{padding:20px}.reference-detail dl{grid-template-columns:1fr;gap:6px}.reference-detail dd{margin-bottom:8px}}
</style>
