<script setup lang="ts">
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { AwPanel, AwStatusTag } from '../../../shared/components'
</script>

<template>
  <AdminPageContainer title="云控协同" subtitle="自建云控服务 · 基本安全消息（BSM）校验与车辆协同调度">
    <div class="cloud-control" data-testid="cloud-control-view">
      <AwPanel title="协同链路能力">
        <div class="capability">
          <strong>BSM 报文记录</strong>
          <span>合成报文服务已停用。尚无四辆 VUT 接入自建云控服务的可核验证据。</span>
          <AwStatusTag status="warning" label="未接入" />
        </div>
        <div class="capability"><strong>隔离测试注入</strong><span>旧版外部云控BSM注入入口已停用。测试脚本仅允许调用自建云控的隔离测试接口。</span><AwStatusTag status="warning" label="未接入" /></div>
        <div class="capability"><strong>各VUT协同调度指令捕获</strong><span>尚未接入云控下行指令通道，不能用本车控制量替代。</span><AwStatusTag status="warning" label="未接入" /></div>
      </AwPanel>

      <p class="muted">如需检查车辆状态，请前往
        <RouterLink to="/sim-workstation">CARLA 仿真工作站</RouterLink>，或在
        <RouterLink to="/data-center">数据中心</RouterLink>查找历史运行记录。
        这些记录无法证明四车协同测试已通过。
      </p>
    </div>
  </AdminPageContainer>
</template>

<style scoped>
.cloud-control { display: flex; flex-direction: column; gap: var(--aw-space-lg); }
.capability { display: grid; grid-template-columns: minmax(160px, .6fr) minmax(200px, 1.5fr) auto; align-items: center; gap: 18px; padding: 16px 0; border-bottom: 1px solid var(--aw-color-border); }.capability:last-child { border-bottom: 0; }
.capability span, .muted { color: var(--aw-color-text-secondary); line-height: 1.7; }
.muted a { color: var(--aw-color-info); }
@media (max-width: 1000px) { .capability { grid-template-columns: 1fr; gap: 10px; } }
</style>
