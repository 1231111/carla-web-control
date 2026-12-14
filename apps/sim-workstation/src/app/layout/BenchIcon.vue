<script setup lang="ts">
defineProps<{ name: string }>()
const paths: Record<string, string> = {
  grid: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  task: 'M6 3h12q2 0 2 2v14q0 2-2 2H6q-2 0-2-2V5q0-2 2-2Z M9 7h6m-7 6 3 3 5-6',
  scene: 'm12 3 9 5-9 5-9-5z M3 13l9 5 9-5 M3 17l9 5 9-5',
  cpu: 'M6 6h12v12H6z M10 10h4v4h-4z M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3',
  monitor: 'M5 4h14q2 0 2 2v10q0 2-2 2H5q-2 0-2-2V6q0-2 2-2Z M12 18v3m-3 0h6',
  activity: 'M2 12h5l3-8 4 16 3-8h5',
  report: 'M5 2h9l5 5v15H5Z M14 2v6h5M9 17v-3m3 3v-6m3 6v-4',
  data: 'M4 5a8 3 0 1 0 16 0 8 3 0 1 0-16 0v14a8 3 0 0 0 16 0V5M4 12a8 3 0 0 0 16 0',
  settings: 'M8 12a4 4 0 1 0 8 0 4 4 0 1 0-8 0 M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2',
  car: 'M3 16l2-7q.5-2 3-2h8q2.5 0 3 2l2 7v3h-2v-2H5v2H3Z M5 12h14M6 14.5h2m8 0h2',
  shield: 'M12 2l8 3v6q0 6-8 11-8-5-8-11V5Z M8 12l3 3 5-6',
  weather: 'M6 12a4 4 0 1 1 6-6M5 2v1M1 7h1m7-3 1-1M20 20H8a4 4 0 1 1 1-8 5 5 0 0 1 10 1 3.5 3.5 0 1 1 1 7Z',
  bolt: 'M13 2 4 14h7l-1 8 10-12h-8z',
  search: 'M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0m12 5 6 6',
  fullscreen: 'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',
  keyboard: 'M2 5h20v14H2z M6 9h.5M10 9h.5M14 9h.5M18 9h.5M6 12h.5M10 12h.5M14 12h.5M18 12h.5M8 15h8',
  toggle: 'M2 4h20v16H2zM9 4v16',
  refresh: 'M21 10a9 9 0 1 0-1 7M21 4v6h-6',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
}
</script>
<template>
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
    stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="paths[name]" /></svg>
</template>
