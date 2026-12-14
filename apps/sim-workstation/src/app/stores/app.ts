import { defineStore } from 'pinia'
import type { RunRecord } from '../../api'

export const useAppStore = defineStore('app', {
  state: () => ({
    sidebarCollapsed: false,
    run: null as (Pick<RunRecord, 'id' | 'runId' | 'algorithmVersionId' | 'dynamicsModel' | 'engine'> & {
      algorithmVersion?: number
    }) | null,
    runState: null as RunRecord['state'] | 'idle' | null,
  }),
  actions: {
    toggleSidebar() { this.sidebarCollapsed = !this.sidebarCollapsed },
    setSidebarCollapsed(value: boolean) { this.sidebarCollapsed = value },
  },
})
