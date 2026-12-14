import { computed, inject, onScopeDispose, ref, watch } from 'vue'
import { routeLocationKey } from 'vue-router'

/** Apply a search result only after its page has loaded successfully.
 * Ordinary refreshes must not reopen dialogs or override a later row click. */
export function useRecordSelection(options: {
  path: string
  label: string
  records: () => readonly { id: string }[]
  select: (id: string | null) => void
  resetFilters?: () => boolean
  reload: () => Promise<void>
  create?: () => void
}) {
  const route = inject(routeLocationKey, null)
  const notice = ref('')
  const request = computed(() => {
    if (!route || route.path !== options.path) return null
    const id = route.query.select
    if (typeof id === 'string' && id.trim()) return { id }
    return options.create && route.query.create === '1' ? { id: null } : null
  })
  let pending = request.value
  onScopeDispose(() => { pending = null })
  let ready = false

  function selectRow(row: Record<string, unknown>): void {
    pending = null
    notice.value = ''
    options.select(String(row.id))
  }
  function loaded(): void {
    ready = true
    if (!pending) return
    const { id } = pending
    if (id === null) {
      pending = null
      options.create?.()
      return
    }
    const found = options.records().some(item => item.id === id)
    if (found) pending = null
    options.select(found ? id : null)
    notice.value = found ? '' : `未找到对应的${options.label}，请核对记录或刷新列表。`
  }
  watch(request, value => {
    pending = value
    notice.value = ''
    if (!value || !ready) return
    if (value.id && options.resetFilters?.()) {
      ready = false
      void options.reload()
    } else {
      loaded()
    }
  })
  if (pending?.id) {
    options.select(null)
    options.resetFilters?.()
  }
  return { notice, selectRow, loaded }
}
