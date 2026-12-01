<template>
  <div class="tab-body scroll" data-testid="history-panel">
    <div class="history-actions">
      <AwButton size="small" :disabled="!ws.canUndo" @click="ws.undo()">撤销</AwButton>
      <AwButton size="small" :disabled="!ws.canRedo" @click="ws.redo()">重做</AwButton>
      <span class="note">命令历史只记真实执行记录；点击一条记录可回退/重做到该步；上限 100 条，超出后最早的命令不可恢复。</span>
    </div>
    <div v-if="ws.droppedHistoryCount > 0" class="history-warn">
      已丢弃 {{ ws.droppedHistoryCount }} 条最旧命令（超出 100 条上限，不可恢复）。
    </div>
    <div v-if="ws.historyEntries.length === 0" class="empty">暂无编辑操作</div>
    <div
      v-for="(entry, i) in ws.historyEntries"
      :key="entry.id"
      class="log-row history-row"
      :class="{ undone: entry.state === 'undone', current: i === doneCount - 1 }"
      :title="entry.state === 'done' ? '点击回退到这一步' : '点击重做到这一步'"
      @click="ws.jumpToHistory(i + 1)"
    >
      <span class="log-time">{{ formatTime(entry.timestamp) }}</span>
      <AwStatusTag :status="entry.state === 'done' ? 'info' : 'default'" :label="entry.state === 'done' ? '已执行' : '已撤销'" />
      <span>{{ entry.label }}</span>
      <span v-if="i === doneCount - 1" class="current-mark">← 当前</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { AwButton, AwStatusTag } from '../../../shared/components'
import { useWorkstationStore } from '../stores/workstation'

const ws = useWorkstationStore()

/** 已执行条数（= Undo 栈深度；点击行号 i 回退/重做到 i+1 条已执行）。 */
const doneCount = computed(() => ws.historyEntries.filter((e) => e.state === 'done').length)

function formatTime(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleTimeString('zh-CN', { hour12: false })
}
</script>

<style scoped>
.history-actions {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}
.note {
  color: var(--aw-color-text-secondary);
  font-size: 11px;
}
.history-warn {
  color: var(--aw-color-warning);
  font-size: 12px;
}
.empty {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
.log-row {
  display: flex;
  gap: 12px;
  align-items: center;
  padding: 3px 0;
  border-bottom: 1px solid var(--aw-color-border);
  font-size: var(--aw-font-size-sm);
}
.log-time {
  color: var(--aw-color-text-secondary);
  font-variant-numeric: tabular-nums;
  flex-shrink: 0;
}
.history-row {
  cursor: pointer;
}
.history-row:hover {
  background: var(--aw-color-panel-secondary);
}
.history-row.undone {
  opacity: 0.55;
}
.current-mark {
  color: var(--aw-color-primary);
  font-size: 11px;
  margin-left: auto;
}
</style>
