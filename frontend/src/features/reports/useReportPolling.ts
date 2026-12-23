import { onScopeDispose, watch, type Ref } from 'vue'
import type { ApiFailure } from '@/shared/api/errors'
import type { ReportDetail } from './reportsApi'

export function useReportPolling(
  detail: Ref<ReportDetail | null>,
  checking: Ref<boolean>,
  error: Ref<ApiFailure | null>,
  refresh: () => Promise<void>,
) {
  let timer: ReturnType<typeof setTimeout> | undefined
  const pending = () =>
    !checking.value &&
    !error.value &&
    (detail.value?.status === 'queued' || detail.value?.status === 'running')
  function stop() {
    clearTimeout(timer)
    timer = undefined
  }
  function schedule() {
    stop()
    if (document.visibilityState !== 'hidden' && pending()) {
      timer = setTimeout(() => {
        if (document.visibilityState !== 'hidden' && pending()) void refresh()
      }, 1500)
    }
  }
  watch(pending, schedule, { flush: 'sync' })
  document.addEventListener('visibilitychange', schedule)
  onScopeDispose(() => {
    document.removeEventListener('visibilitychange', schedule)
    stop()
  })
}
