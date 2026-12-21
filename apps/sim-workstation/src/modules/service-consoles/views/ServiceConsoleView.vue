<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AwDialog } from '../../../shared/components'
import VehiclePreview3D from '../../dashboard/views/VehiclePreview3D.vue'
import {
  SERVICE_DEFINITIONS, serviceById, servicePath,
  type ServiceId, type ServiceOperation, type ServiceState,
} from '../models/services'

const props = defineProps<{ serviceId: ServiceId }>()
const service = computed(() => serviceById(props.serviceId))
const inspectorTab = ref<'operations' | 'flows' | 'deployment'>('operations')
const keyword = ref('')
const stateFilter = ref<'all' | ServiceState>('all')
const selected = ref<ServiceOperation | null>(null)

watch(() => props.serviceId, () => {
  inspectorTab.value = 'operations'
  keyword.value = ''
  stateFilter.value = 'all'
  selected.value = null
})

const visibleOperations = computed(() => service.value.operations.filter(operation =>
  (stateFilter.value === 'all' || operation.state === stateFilter.value)
  && (!keyword.value.trim() || `${operation.name}${operation.detail}`.includes(keyword.value.trim()))))

const stateClass = (state: ServiceState) => `state-${state}`
const filterOptions: Array<{ value: 'all' | ServiceState; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'ready', label: '已接通' },
  { value: 'partial', label: '部分接通' },
  { value: 'offline', label: '未接入' },
]
</script>

<template>
  <section class="service-console" :data-testid="`service-console-${service.id}`">
    <nav class="service-rail" aria-label="服务运行台">
      <span class="rail-title">服务</span>
      <RouterLink v-for="item in SERVICE_DEFINITIONS" :key="item.id" :to="servicePath(item.id)"
        class="rail-item" :class="{ active: item.id === service.id }"
        :aria-current="item.id === service.id ? 'page' : undefined"
        :data-testid="`service-rail-${item.id}`">
        <small>{{ item.index }}</small>
        <strong>{{ item.shortTitle }}</strong>
        <i :class="stateClass(item.state)" aria-hidden="true" />
      </RouterLink>
    </nav>

    <main class="viewport" :class="`visual-${service.visual}`">
      <template v-if="service.visual === 'vehicle'">
        <VehiclePreview3D class="vehicle-stage"
          :model="service.id === 'cloud' ? 'patrol-suv' : 'concept-sedan'"
          :label="service.title" />
        <div class="flow-field vehicle-flows" aria-hidden="true">
          <span v-for="flow in service.flows.slice(0, 3)" :key="`${flow.from}-${flow.to}`" class="flow-line">
            <b>{{ flow.from }}</b><em>{{ flow.kind }}</em><b>{{ flow.to }}</b>
          </span>
        </div>
      </template>
      <div v-else class="environment-stage" aria-hidden="true">
        <div class="flow-field">
          <span v-for="flow in service.flows" :key="`${flow.from}-${flow.to}`" class="flow-line">
            <b>{{ flow.from }}</b><em>{{ flow.kind }}</em><b>{{ flow.to }}</b>
          </span>
        </div>
        <div v-if="service.visual === 'archive'" class="archive-lanes">
          <span>相机原始包</span><span>激光原始包</span><span>雷达原始包</span><span>证据清单</span>
        </div>
        <div v-else-if="service.visual === 'nodes'" class="node-lanes">
          <span>仿真节点</span><span>算法节点</span><span>存储节点</span><span>网络节点</span><span>工作站</span>
        </div>
        <div v-else class="topology-lanes">
          <span>任务</span><span>注册</span><span>权限</span><span>报告</span>
        </div>
      </div>

      <div class="viewport-shade" aria-hidden="true" />
      <header class="service-heading">
        <div>
          <p>{{ service.index }} · {{ service.node }}</p>
          <h1>{{ service.title }}</h1>
          <span>{{ service.summary }}</span>
        </div>
        <div class="current-state">
          <i :class="stateClass(service.state)" aria-hidden="true" />
          <strong>{{ service.currentState }}</strong>
          <small>{{ service.deployment }}</small>
        </div>
      </header>

      <div class="metric-strip" aria-label="服务关键状态">
        <div v-for="metric in service.metrics" :key="metric.label">
          <small>{{ metric.label }}</small>
          <strong>{{ metric.value }}</strong>
          <span>{{ metric.note }}</span>
        </div>
      </div>

      <footer class="timeline" aria-label="服务处理顺序">
        <span v-for="(step, index) in service.timeline" :key="step">
          <small>{{ String(index + 1).padStart(2, '0') }}</small>{{ step }}
        </span>
      </footer>
    </main>

    <aside class="inspector" aria-label="服务检查器">
      <div class="inspector-head">
        <div>
          <small>检查器</small>
          <strong>{{ service.title }}</strong>
        </div>
        <RouterLink class="primary-action" :to="service.primaryPath">{{ service.primaryLabel }}</RouterLink>
      </div>

      <p class="boundary">{{ service.boundary }}</p>

      <div class="inspector-tabs" role="tablist" aria-label="检查内容">
        <button type="button" role="tab" :aria-selected="inspectorTab === 'operations'"
          :class="{ active: inspectorTab === 'operations' }" @click="inspectorTab = 'operations'">能力</button>
        <button type="button" role="tab" :aria-selected="inspectorTab === 'flows'"
          :class="{ active: inspectorTab === 'flows' }" @click="inspectorTab = 'flows'">通信</button>
        <button type="button" role="tab" :aria-selected="inspectorTab === 'deployment'"
          :class="{ active: inspectorTab === 'deployment' }" @click="inspectorTab = 'deployment'">落位</button>
      </div>

      <template v-if="inspectorTab === 'operations'">
        <div class="operation-tools">
          <input v-model="keyword" type="search" placeholder="查找能力" aria-label="查找能力">
          <div class="state-filters" aria-label="按状态筛选">
            <button v-for="option in filterOptions" :key="option.value" type="button"
              :class="{ active: stateFilter === option.value }"
              @click="stateFilter = option.value">{{ option.label }}</button>
          </div>
        </div>
        <div class="operation-list">
          <button v-for="operation in visibleOperations" :key="operation.name" type="button"
            class="operation-row" :data-testid="`service-operation-${operation.name}`"
            @click="selected = operation">
            <i :class="stateClass(operation.state)" aria-hidden="true" />
            <span><strong>{{ operation.name }}</strong><small>{{ operation.detail }}</small></span>
            <em>{{ operation.stateLabel }}</em>
          </button>
          <p v-if="visibleOperations.length === 0" class="empty">没有符合条件的能力</p>
        </div>
        <section class="inspector-flows" aria-label="通信路径摘要">
          <header><strong>通信路径</strong><button type="button" @click="inspectorTab = 'flows'">查看全部</button></header>
          <p v-for="flow in service.flows.slice(0, 3)" :key="`${flow.from}-${flow.to}`">
            <span>{{ flow.from }} → {{ flow.to }}</span><em>{{ flow.kind }}</em>
          </p>
        </section>
      </template>

      <div v-else-if="inspectorTab === 'flows'" class="detail-list">
        <div v-for="flow in service.flows" :key="`${flow.from}-${flow.to}-${flow.kind}`">
          <span><strong>{{ flow.from }} → {{ flow.to }}</strong><small>{{ flow.detail }}</small></span>
          <em>{{ flow.kind }}</em>
        </div>
      </div>

      <dl v-else class="detail-list deployment-list">
        <div><dt>目标节点</dt><dd>{{ service.node }}</dd></div>
        <div><dt>部署方式</dt><dd>{{ service.deployment }}</dd></div>
        <div><dt>当前状态</dt><dd>{{ service.currentState }}</dd></div>
        <div><dt>职责边界</dt><dd>{{ service.boundary }}</dd></div>
        <div><dt>验收边界</dt><dd>当前页面不代表集群性能或生产验收通过</dd></div>
      </dl>
    </aside>

    <AwDialog :model-value="selected !== null" :title="selected?.name ?? ''" width="560px"
      :show-cancel="false" confirm-text="关闭" @update:model-value="selected = null"
      @confirm="selected = null">
      <div v-if="selected" class="operation-detail">
        <p><i :class="stateClass(selected.state)" aria-hidden="true" />{{ selected.stateLabel }}</p>
        <span>{{ selected.detail }}</span>
        <dl>
          <div><dt>输入</dt><dd>{{ selected.input }}</dd></div>
          <div><dt>输出</dt><dd>{{ selected.output }}</dd></div>
          <div><dt>所属服务</dt><dd>{{ service.title }} · {{ service.node }}</dd></div>
        </dl>
        <RouterLink class="detail-action" :to="selected.actionPath">{{ selected.actionLabel }}</RouterLink>
      </div>
    </AwDialog>
  </section>
</template>

<style scoped>
.service-console {
  flex: 1; min-height: 0; min-width: 0; display: grid;
  grid-template-columns: 86px minmax(0, 1fr) 348px; gap: 10px;
  padding: 4px 14px 14px 0; color: var(--aw-color-text-primary);
}
.service-rail {
  display: flex; flex-direction: column; align-items: stretch; gap: 4px;
  padding: 12px 7px; border-radius: 18px; background: var(--glass-bg-soft);
  box-shadow: var(--glass-highlight);
}
.rail-title { padding: 0 6px 8px; color: var(--bench-muted); font-size: 11px; letter-spacing: .18em; }
.rail-item {
  position: relative; display: grid; grid-template-columns: 18px 1fr 7px; align-items: center;
  gap: 5px; min-height: 48px; padding: 7px 6px; border-radius: 12px;
  color: var(--aw-color-text-secondary); text-decoration: none;
  transition: background .16s, color .16s, transform .16s;
}
.rail-item small { font: 700 9px var(--bench-mono); color: var(--bench-faint); }
.rail-item strong { font-size: 12.5px; white-space: nowrap; }
.rail-item:hover { color: var(--aw-color-text-primary); transform: translateX(2px); }
.rail-item.active { color: var(--aw-color-text-primary); background: var(--bench-accent-dim); }
.rail-item.active::before {
  content: ''; position: absolute; left: -7px; top: 12px; bottom: 12px; width: 3px;
  border-radius: 3px; background: var(--aw-color-primary);
  box-shadow: 0 0 12px rgb(53 208 127 / 55%);
}
i { width: 7px; height: 7px; border-radius: 50%; display: inline-block; flex: none; }
.state-ready { background: var(--aw-color-success); box-shadow: 0 0 0 3px rgb(53 208 127 / 16%); }
.state-partial { background: var(--aw-color-warning); box-shadow: 0 0 0 3px rgb(232 163 61 / 16%); }
.state-offline { background: var(--bench-faint); box-shadow: 0 0 0 3px rgb(128 140 132 / 14%); }

.viewport {
  position: relative; min-width: 0; min-height: 0; overflow: hidden; border-radius: 22px;
  background:
    linear-gradient(90deg, rgb(7 13 15 / 54%), transparent 55%, rgb(7 13 15 / 42%)),
    url('/backgrounds/factory-panorama.jpg') center / cover;
  box-shadow: var(--glass-highlight), var(--glass-shadow);
  isolation: isolate;
}
.vehicle-stage, .environment-stage { position: absolute; inset: 0; }
.viewport .vehicle-stage { border-radius: 0; background: transparent; }
.vehicle-stage :deep(.stage) { height: 100%; }
.vehicle-stage :deep(.hint) { display: none; }
.environment-stage {
  background:
    linear-gradient(90deg, rgb(7 13 15 / 72%), rgb(7 13 15 / 18%) 55%, rgb(7 13 15 / 58%)),
    url('/backgrounds/factory-panorama.jpg') center / cover;
}
.environment-stage::after {
  content: ''; position: absolute; inset: auto 0 0; height: 42%;
  background: linear-gradient(transparent, rgb(5 10 12 / 78%));
}
.flow-field {
  position: absolute; left: 7%; right: 7%; top: 31%; display: grid; gap: 18px;
}
.flow-line {
  display: grid; grid-template-columns: minmax(120px, 1fr) auto minmax(120px, 1fr);
  align-items: center; gap: 14px; color: #eef5f0; text-shadow: 0 2px 12px rgb(0 0 0 / 70%);
}
.flow-line::before {
  content: ''; grid-column: 1 / -1; grid-row: 1; height: 1px;
  background: linear-gradient(90deg, transparent, rgb(83 199 192 / 78%), rgb(53 208 127 / 88%), transparent);
}
.flow-line b, .flow-line em { grid-row: 1; position: relative; z-index: 1; font-size: 12px; }
.flow-line b:first-of-type { grid-column: 1; }
.flow-line em { grid-column: 2; }
.flow-line b:last-of-type { grid-column: 3; text-align: right; }
.vehicle-flows { z-index: 1; top: 34%; pointer-events: none; }
.flow-line em {
  padding: 4px 9px; border-radius: 999px; background: rgb(10 18 20 / 72%);
  color: #9ee8c0; font-style: normal; backdrop-filter: blur(8px);
}
.archive-lanes, .node-lanes, .topology-lanes {
  position: absolute; left: 7%; right: 7%; bottom: 24%; z-index: 1;
  display: flex; justify-content: space-between; gap: 10px;
}
.archive-lanes span, .node-lanes span, .topology-lanes span {
  padding: 7px 11px; border-radius: 999px; background: rgb(10 18 20 / 58%);
  color: #dce8df; font-size: 11.5px; backdrop-filter: blur(10px);
}
.viewport-shade {
  position: absolute; inset: 0; z-index: 2; pointer-events: none;
  background:
    linear-gradient(180deg, rgb(5 10 12 / 66%), transparent 34%),
    linear-gradient(0deg, rgb(5 10 12 / 78%), transparent 34%);
}
.service-heading {
  position: absolute; z-index: 3; left: 26px; right: 26px; top: 22px;
  display: flex; align-items: flex-start; justify-content: space-between; gap: 24px;
  color: #f2f7f3; text-shadow: 0 2px 16px rgb(0 0 0 / 62%);
}
.service-heading p { margin: 0 0 4px; color: #9ee8c0; font: 700 11px var(--bench-mono); letter-spacing: .14em; }
.service-heading h1 { margin: 0; font-size: clamp(28px, 3vw, 44px); line-height: 1.08; letter-spacing: .02em; }
.service-heading span { display: block; max-width: 680px; margin-top: 9px; color: rgb(238 246 240 / 82%); line-height: 1.65; }
.current-state {
  flex: none; display: grid; grid-template-columns: auto auto; align-items: center; gap: 3px 8px;
  padding: 11px 13px; border-radius: 15px; background: rgb(9 16 18 / 58%);
  backdrop-filter: blur(14px) saturate(1.25); box-shadow: inset 0 1px 0 rgb(255 255 255 / 12%);
}
.current-state strong { font-size: 13px; }
.current-state small { grid-column: 2; color: rgb(238 246 240 / 68%); }
.metric-strip {
  position: absolute; z-index: 3; left: 26px; right: 26px; bottom: 72px;
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px;
  color: #f2f7f3; text-shadow: 0 2px 12px rgb(0 0 0 / 68%);
}
.metric-strip div { min-width: 0; padding-top: 10px; border-top: 1px dashed rgb(255 255 255 / 34%); }
.metric-strip small, .metric-strip span { display: block; color: rgb(238 246 240 / 68%); font-size: 11px; }
.metric-strip strong { display: block; margin: 3px 0; font-size: 19px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.timeline {
  position: absolute; z-index: 3; left: 26px; right: 26px; bottom: 22px;
  display: flex; justify-content: space-between; gap: 12px; color: rgb(238 246 240 / 82%);
  font-size: 12px; white-space: nowrap;
}
.timeline span { display: flex; align-items: center; gap: 7px; }
.timeline span:not(:last-child)::after {
  content: ''; width: clamp(18px, 4vw, 64px); height: 1px; margin-left: 8px;
  background: linear-gradient(90deg, rgb(53 208 127 / 72%), rgb(255 255 255 / 18%));
}
.timeline small { color: #9ee8c0; font: 700 9px var(--bench-mono); }

.inspector {
  min-height: 0; overflow: auto; padding: 16px; border-radius: 22px;
  background: var(--glass-bg); backdrop-filter: var(--glass-blur-soft);
  box-shadow: var(--glass-highlight), var(--glass-shadow);
}
.inspector-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.inspector-head small { display: block; color: var(--bench-muted); font-size: 11px; letter-spacing: .16em; }
.inspector-head strong { font-size: 16px; }
.primary-action, .detail-action {
  flex: none; padding: 8px 12px; border-radius: 10px; background: var(--aw-color-primary);
  color: #07130c; font-size: 12.5px; font-weight: 750; text-decoration: none;
}
.boundary { margin: 14px 0; color: var(--aw-color-text-secondary); line-height: 1.7; font-size: 12.5px; }
.inspector-tabs { display: flex; gap: 4px; padding: 4px; border-radius: 12px; background: var(--glass-bg-soft); }
.inspector-tabs button {
  flex: 1; padding: 7px 8px; border-radius: 9px; background: transparent;
  color: var(--bench-muted); cursor: pointer;
}
.inspector-tabs button.active { background: var(--bench-accent-dim); color: var(--aw-color-text-primary); font-weight: 700; }
.operation-tools { display: grid; gap: 9px; margin: 14px 0 8px; }
.operation-tools input {
  width: 100%; padding: 9px 11px; border-radius: 10px; background: var(--bench-inset);
  color: var(--aw-color-text-primary); outline: none;
}
.state-filters { display: flex; flex-wrap: wrap; gap: 5px; }
.state-filters button {
  padding: 5px 9px; border-radius: 999px; background: var(--glass-bg-soft);
  color: var(--bench-muted); cursor: pointer; font-size: 11.5px;
}
.state-filters button.active { background: var(--bench-accent-dim); color: var(--aw-color-text-primary); }
.operation-list, .detail-list { display: grid; }
.operation-row {
  display: grid; grid-template-columns: 8px minmax(0, 1fr) auto; align-items: start; gap: 10px;
  width: 100%; padding: 13px 2px; background: transparent; color: inherit; text-align: left;
  border-bottom: 1px dashed var(--bench-dash); cursor: pointer;
}
.operation-row:hover strong { color: var(--aw-color-primary); }
.operation-row i { margin-top: 6px; }
.operation-row strong, .detail-list strong { display: block; font-size: 13px; }
.operation-row small, .detail-list small {
  display: block; margin-top: 3px; color: var(--bench-muted); line-height: 1.55; font-size: 11.5px;
}
.operation-row em, .detail-list em {
  color: var(--bench-muted); font-size: 11px; font-style: normal; white-space: nowrap;
}
.empty { color: var(--bench-muted); text-align: center; padding: 24px 0; }
.inspector-flows { margin-top: 18px; padding-top: 14px; border-top: 1px dashed var(--bench-dash); }
.inspector-flows header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.inspector-flows header strong { font-size: 12.5px; letter-spacing: .08em; }
.inspector-flows header button { background: transparent; color: var(--aw-color-primary); cursor: pointer; font-size: 11.5px; }
.inspector-flows p {
  display: flex; justify-content: space-between; gap: 12px; margin: 0; padding: 8px 0;
  color: var(--aw-color-text-secondary); font-size: 12px; border-bottom: 1px dashed var(--bench-dash);
}
.inspector-flows em { color: var(--bench-muted); font-style: normal; white-space: nowrap; }
.detail-list > div {
  display: flex; justify-content: space-between; gap: 16px; padding: 13px 2px;
  border-bottom: 1px dashed var(--bench-dash);
}
.deployment-list { margin: 8px 0 0; }
.deployment-list dt { flex: none; color: var(--bench-muted); }
.deployment-list dd { margin: 0; text-align: right; line-height: 1.6; }
.operation-detail p { display: flex; align-items: center; gap: 8px; margin: 0 0 8px; font-weight: 700; }
.operation-detail > span { color: var(--aw-color-text-secondary); line-height: 1.7; }
.operation-detail dl { margin: 16px 0; }
.operation-detail dl div {
  display: flex; justify-content: space-between; gap: 18px; padding: 9px 0;
  border-bottom: 1px dashed var(--bench-dash);
}
.operation-detail dt { color: var(--bench-muted); }
.operation-detail dd { margin: 0; text-align: right; }
.detail-action { display: inline-block; }

@media (max-width: 1280px) {
  .service-console { grid-template-columns: 64px minmax(0, 1fr) 308px; }
  .service-heading span { max-width: 520px; }
}
@media (max-width: 980px) {
  .service-console { grid-template-columns: 56px minmax(0, 1fr); padding-right: 10px; }
  .inspector { display: none; }
  .rail-item { grid-template-columns: 1fr; justify-items: center; }
  .rail-item small, .rail-item i { display: none; }
  .metric-strip { grid-template-columns: 1fr; gap: 6px; bottom: 64px; }
  .metric-strip div:nth-child(n+2) { display: none; }
  .timeline span:nth-child(even) { display: none; }
}
@media (prefers-reduced-motion: reduce) {
  .rail-item { transition: none; }
}
</style>
