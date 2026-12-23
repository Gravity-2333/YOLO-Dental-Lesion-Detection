import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
export {
  canKeepReadSnapshot as canKeepHistorySnapshot,
  readFailureMessage as historyReadMessage,
} from '@/shared/api/errors'
export type HistoryTask = components['schemas']['TaskDetail']
function uniqueOrdinals(task: HistoryTask) {
  return new Set(task.items.map((item) => item.ordinal)).size === task.items.length
}
export function createTaskHistoryApi(client: Pick<ApiClient, 'request'>) {
  return {
    list(page: number, signal?: AbortSignal, patient?: string, trashed = false) {
      if (patient !== undefined && !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(patient))
        return invalidResponse()
      return client.request('/tasks', {
        query: { page, page_size: 20, patient_id: patient, trashed },
        signal,
        decode(value) {
          const result = decodeSchema('Page_TaskDetail_', value)
          if (
            result.page !== page ||
            result.page_size !== 20 ||
            result.items.length > 20 ||
            !result.items.every(uniqueOrdinals) ||
            (patient !== undefined && result.items.some((item) => item.patient_id !== patient)) ||
            new Set(result.items.map((item) => item.task_id)).size !== result.items.length
          )
            return invalidResponse()
          return result
        },
      })
    },
    detail(selected: HistoryTask, signal?: AbortSignal) {
      if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(selected.task_id)) return invalidResponse()
      return client.request(`/tasks/${selected.task_id}`, {
        signal,
        decode(value) {
          const result = decodeSchema('TaskDetail', value)
          if (
            result.task_id !== selected.task_id ||
            result.patient_id !== selected.patient_id ||
            !uniqueOrdinals(result)
          )
            return invalidResponse()
          return result
        },
      })
    },
  }
}
