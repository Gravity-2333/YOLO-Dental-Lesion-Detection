import { computed, onScopeDispose, ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import type { ApiClient } from '@/shared/api/client'
import { createHistoryRecycleApi } from './historyRecycleApi'
export function useHistoryRecycleGuard(client: Pick<ApiClient, 'request'>, refresh: () => void) {
  const singleLocked = ref(false),
    batchLocked = ref(false),
    selectedId = ref(''),
    trashed = ref(false),
    notice = ref('')
  const locked = computed(() => singleLocked.value || batchLocked.value)
  const api = createHistoryRecycleApi(client)
  function toggleRecord(id: string) {
    if (!locked.value) selectedId.value = selectedId.value === id ? '' : id
  }
  function changed(inTrash: boolean, count: number) {
    refresh()
    notice.value = `已确认 ${count} 条历史记录在${inTrash ? '回收站' : '正常列表'}中。`
  }
  onBeforeRouteLeave(() => !locked.value)
  onBeforeRouteUpdate(() => !locked.value)
  function warn(event: BeforeUnloadEvent) {
    if (!locked.value) return
    event.preventDefault()
    event.returnValue = ''
  }
  window.addEventListener('beforeunload', warn)
  onScopeDispose(() => window.removeEventListener('beforeunload', warn))
  return {
    api,
    locked,
    singleLocked,
    batchLocked,
    selectedId,
    trashed,
    notice,
    changed,
    toggleRecord,
  }
}
