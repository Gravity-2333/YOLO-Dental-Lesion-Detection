import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
export type HistoryState = components['schemas']['HistoryLifecycleState']
export type HistoryKind = HistoryState['kind']
export type HistoryBatchRequest = components['schemas']['HistoryBatchRequest']
export type HistoryBatchPreview = components['schemas']['HistoryBatchPreview']
export type HistoryRecycleApi = ReturnType<typeof createHistoryRecycleApi>
function path(kind: HistoryKind, id: string) {
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(id)) return invalidResponse()
  return `/history/${kind}/${id}/lifecycle`
}
export function createHistoryRecycleApi(client: Pick<ApiClient, 'request'>) {
  return {
    state(kind: HistoryKind, id: string, signal?: AbortSignal) {
      return client.request(path(kind, id), {
        signal,
        decode(value) {
          const result = decodeSchema('HistoryLifecycleState', value)
          return result.kind === kind && result.resource_id === id ? result : invalidResponse()
        },
      })
    },
    change(
      kind: HistoryKind,
      id: string,
      body: components['schemas']['HistoryLifecycleRequest'],
      signal?: AbortSignal,
    ) {
      return client.request(path(kind, id), {
        method: 'POST',
        protection: 'lease',
        body,
        signal,
        decode(value) {
          const result = decodeSchema('HistoryLifecycleState', value)
          if (
            result.kind !== kind ||
            result.resource_id !== id ||
            result.revision !== body.expected_revision + 1 ||
            result.state !== (body.trashed ? 'trashed' : 'active')
          )
            return invalidResponse()
          return result
        },
      })
    },
    preview(kind: HistoryKind, patient: string, trashed: boolean, signal?: AbortSignal) {
      return client.request(`/history/${kind}/recycle-preview`, {
        query: { patient_reference: patient, trashed },
        signal,
        decode(value) {
          const result = decodeSchema('HistoryBatchPreview', value)
          if (
            result.kind !== kind ||
            result.patient_reference !== patient ||
            result.trashed !== trashed ||
            new Set(result.entries.map((item) => item.resource_id)).size !== result.entries.length
          )
            return invalidResponse()
          return result
        },
      })
    },
    batch(body: HistoryBatchRequest, key: string, signal?: AbortSignal) {
      return client.request('/history/recycle-batch', {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode(value) {
          const result = decodeSchema('HistoryBatchResult', value)
          if (
            result.kind !== body.kind ||
            result.patient_reference !== body.patient_reference ||
            result.trashed !== body.trashed ||
            result.count !== body.entries.length
          )
            return invalidResponse()
          return result
        },
      })
    },
  }
}
