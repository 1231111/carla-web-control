/**
 * src/app/stores/app.ts — P02 管理平台框架：应用级 store。
 * P01 只接入 createPinia，未建 store；P02 在此建立第一个 store。
 * 目前只有侧栏折叠状态（Header 的开关与 Sidebar 的渲染共享）；
 * 后端连接状态走 useBackendStatus 组合式函数，不进 store。
 */
import { defineStore } from 'pinia'

export const useAppStore = defineStore('app', {
  state: () => ({
    /** 侧栏是否折叠 */
    sidebarCollapsed: false as boolean,
  }),
  actions: {
    toggleSidebar(): void {
      this.sidebarCollapsed = !this.sidebarCollapsed
    },
    setSidebarCollapsed(value: boolean): void {
      this.sidebarCollapsed = value
    },
  },
})
