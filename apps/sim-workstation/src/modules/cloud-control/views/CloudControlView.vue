<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { AwButton, AwEmpty, AwPanel, AwSelect, AwStatusTag, AwTable } from '../../../shared/components'
import { numberText } from '../../closed-loop/models/runtime'
import { BSM_ATTRIBUTION_NOTE, coverageText, createBsmMonitor } from '../models/bsmMonitor'

const monitor = createBsmMonitor()
const { engine, sample, loading, error, exporting, observedAt, limit } = monitor
const source = computed(() => !engine.value ? '来源未确认' : engine.value.adapter === 'demo' ? 'DEMO 适配器缓冲报文' : '引擎适配器缓冲报文')
const rows = computed(() => (sample.value?.records ?? []).map((r, index) => ({
  id: index, frameId: numberText(r.frameId, 0), simTime: numberText(r.simTime, 3), vehicleId: r.vehicleId,
  x: numberText(r.x, 3), y: numberText(r.y, 3), heading: numberText(r.headingDeg), speed: numberText(r.speed), accel: numberText(r.accel),
})))
const columns = [
  { prop: 'vehicleId', label: '车辆 ID', width: 140 }, { prop: 'frameId', label: '帧', width: 90 },
  { prop: 'simTime', label: '仿真时刻 / s', width: 130 }, { prop: 'x', label: 'X / m' }, { prop: 'y', label: 'Y / m' },
  { prop: 'heading', label: '航向 / °' }, { prop: 'speed', label: '速度 / m/s' }, { prop: 'accel', label: '加速度 / m/s²', width: 150 },
]
async function download(format: 'json' | 'csv') {
  const result = await monitor.exportData(format)
  if (!result) return
  const url = URL.createObjectURL(result.blob), link = document.createElement('a')
  try { link.href = url; link.download = result.filename; document.body.appendChild(link); link.click() }
  finally { link.remove(); URL.revokeObjectURL(url) }
}
onMounted(() => { void monitor.mount() })
onUnmounted(() => monitor.dispose())
</script>

<template>
  <AdminPageContainer title="云控协同" subtitle="BSM报文观察与导出；外部云控注入和VUT调度捕获能力单独标识">
    <div class="cloud-control" data-testid="cloud-control-view">
      <div class="actions"><AwStatusTag :status="engine?.adapter === 'demo' ? 'warning' : 'info'" :label="source" /><span>上次读取 {{ observedAt ?? '—' }}</span><AwButton :loading="loading" data-testid="cloud-control-refresh" @click="monitor.refresh">刷新</AwButton></div>
      <p v-if="error" class="error" role="alert" data-testid="cloud-control-error">{{ error }}</p>
      <AwPanel title="协同链路能力">
        <div class="capability"><strong>仿真BSM生成与记录</strong><span>观察后端适配器保留的报文，不在前端合成；单条报文未提供Run归属。</span><AwStatusTag status="info" label="已提供观察与导出" /></div>
        <div class="capability"><strong>外部云控BSM注入</strong><span>尚无目标端点、时间戳/坐标/速度注入协议及发送确认。</span><AwStatusTag status="warning" label="未接入" /></div>
        <div class="capability"><strong>各VUT协同调度指令捕获</strong><span>尚未接入云控下行指令通道，不能用本车控制量替代。</span><AwStatusTag status="warning" label="未接入" /></div>
      </AwPanel>

      <AwPanel title="适配器缓冲区" subtitle="每3秒读取；观察上下文变化时清除页面旧样本并重新读取">
        <p class="attribution" data-testid="cloud-control-attribution">{{ BSM_ATTRIBUTION_NOTE }}</p>
        <dl><div><dt>观察上下文 Run（非报文归属）</dt><dd>{{ engine?.runRecord?.runId ?? '尚无执行实例' }}</dd></div><div><dt>上下文运行状态</dt><dd>{{ engine?.runRecord?.state ?? '—' }}</dd></div><div><dt>缓冲区记录数</dt><dd>{{ sample?.count ?? '—' }}</dd></div><div><dt>后端当前车辆ID元数据</dt><dd>{{ sample?.vehicleIds.join('、') || '—' }}</dd></div></dl>
        <p data-testid="cloud-control-coverage">{{ coverageText(sample) }}</p>
        <p class="muted">BSM接口未提供独立Run来源字段，适配器可能保留之前Run的报文。读取前后上下文稳定不能证明单条报文属于所显示的Run；车辆ID元数据也不能替代缓冲报文归属。报文数量、车辆ID数量不代表当前场景四车同时运行或云控协同测试已验收。</p>
      </AwPanel>

      <AwPanel title="BSM报文样本" subtitle="坐标为平台局部坐标，不是地理经纬度；不支持的字段保持缺失">
        <div class="actions">
          <AwSelect :model-value="limit" :options="[{ label: '最近100条', value: 100 }, { label: '最近500条', value: 500 }, { label: '最近1000条', value: 1000 }]" :clearable="false" aria-label="BSM样本条数" @update:model-value="limit = Number($event); monitor.refresh()" />
          <AwButton :disabled="!sample?.records.length || exporting" :loading="exporting" data-testid="cloud-control-json" @click="download('json')">导出全部保留记录 JSON</AwButton>
          <AwButton :disabled="!sample?.records.length || exporting" :loading="exporting" data-testid="cloud-control-csv" @click="download('csv')">导出全部保留记录 CSV</AwButton>
        </div>
        <AwTable :columns="columns" :data="rows" :loading="loading" row-key="id" aria-label="BSM报文样本" />
        <AwEmpty v-if="!loading && rows.length === 0" description="尚无适配器缓冲样本。本页不会自动连接引擎或启动测试，也不能确认记录的Run归属。" />
        <p class="muted">列表为缓冲区最近{{ limit }}条；导出后端全部保留记录，文件名按适配器与读取时间命名，不按Run归档。期间若观察上下文改变则取消下载；JSON/CSV导出不等于已发送到外部云控平台。</p>
      </AwPanel>
      <p class="muted">招标§2.4要求的至少4辆网联车、可控伪造BSM注入及每辆VUT调度指令记录，仍需真实外部云控协议与端到端验证。</p>
    </div>
  </AdminPageContainer>
</template>

<style scoped>
.cloud-control { display: flex; flex-direction: column; gap: var(--aw-space-lg); }.actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--aw-space-sm); margin-bottom: 12px; }
.capability { display: grid; grid-template-columns: minmax(160px, .6fr) minmax(200px, 1.5fr) auto; align-items: center; gap: 18px; padding: 16px 0; border-bottom: 1px solid var(--aw-color-border); }.capability:last-child { border-bottom: 0; }
.capability span, dt, .muted { color: var(--aw-color-text-secondary); }.muted { line-height: 1.7; margin-bottom: 0; }.error { color: var(--aw-color-danger); }.attribution { color: var(--aw-color-warning); margin-top: 0; }
dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin: 0; }dd { margin: 8px 0 0; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
@media (max-width: 1000px) { .capability { grid-template-columns: 1fr; gap: 10px; } }
</style>
