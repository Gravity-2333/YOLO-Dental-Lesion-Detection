import type { ApiClient } from '@/shared/api/client'
import { decodeSchema } from '@/shared/api/decodeSchema'

export function createMaintenanceApi(client: Pick<ApiClient, 'request'>) {
  return {
    status(signal?: AbortSignal) {
      return client.request('/maintenance/status', {
        signal,
        decode: (value) => decodeSchema('MaintenanceStatus', value),
      })
    },
  }
}
