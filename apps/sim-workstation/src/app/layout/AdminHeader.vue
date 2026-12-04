<!-- src/app/layout/AdminHeader.vue — P02 管理平台框架：顶栏。
  平台名、项目/场景上下文占位、用户区占位、侧栏折叠开关、进入仿真工作站入口。
  上下文与用户均为占位（RBAC/项目选择是 P16 的事），明确写“未选择/占位”，
  不用假数据冒充。 -->
<script setup lang="ts">
import { AwButton } from '../../shared/components'
import { useAppStore } from '../stores/app'
import { useRoute } from 'vue-router'
import { useSystemStore } from '../../modules/system/stores/system'

const appStore = useAppStore()
const route = useRoute()
const system = useSystemStore()

function openWorkstation(): void {
  window.open('/sim-workstation', '_blank', 'noopener')
}
</script>

<template>
  <header class="admin-header" data-testid="admin-header">
    <div class="header-left">
      <AwButton
        variant="default"
        size="small"
        :aria-label="appStore.sidebarCollapsed ? '展开侧栏' : '收起侧栏'"
        data-testid="sidebar-toggle"
        @click="appStore.toggleSidebar()"
      >
        {{ appStore.sidebarCollapsed ? '展开侧栏' : '收起侧栏' }}
      </AwButton>
      <span class="platform-name">AW-HIL · 自动驾驶 AI 在环测试平台</span>
    </div>
    <div class="header-context" data-testid="header-context">
      <span class="context-item">{{ route.meta.title || '管理首页' }}</span>
    </div>
    <div class="header-right">
      <RouterLink to="/system" class="user-area" data-testid="user-area" title="查看当前本地权限身份及审计；正式登录认证尚待部署">{{ system.actor?.name || '本地权限模式' }}</RouterLink>
      <AwButton
        variant="primary"
        size="small"
        aria-label="进入仿真工作站（新窗口打开）"
        data-testid="open-workstation"
        @click="openWorkstation"
      >
        进入仿真工作站
      </AwButton>
    </div>
  </header>
</template>

<style scoped>
.admin-header {
  display: flex;
  align-items: center;
  gap: var(--aw-space-lg);
  height: 56px;
  flex: none;
  padding: 0 var(--aw-space-lg);
  background: var(--aw-color-panel);
  border-bottom: 1px solid var(--aw-color-border);
  color: var(--aw-color-text-primary);
}
.header-left {
  display: flex;
  align-items: center;
  gap: var(--aw-space-md);
  min-width: 0;
}
.platform-name {
  font-size: var(--aw-font-size-lg);
  font-weight: var(--aw-font-weight-bold);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.header-context {
  display: flex;
  gap: var(--aw-space-lg);
  margin-left: var(--aw-space-lg);
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
  white-space: nowrap;
}
.placeholder {
  color: var(--aw-color-text-secondary);
}
.header-right {
  display: flex;
  align-items: center;
  gap: var(--aw-space-md);
  margin-left: auto;
  white-space: nowrap;
}
.user-area {
  text-decoration: none;
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
}
@media (max-width: 1450px) {
  .header-context { display: none; }
  .platform-name { font-size: var(--aw-font-size-md); }
}
</style>
