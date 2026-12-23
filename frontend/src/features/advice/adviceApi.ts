import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
export type AdviceRequest = components['schemas']['AdviceRequest']
export type AdviceDetail = components['schemas']['AdviceDetail']
export type AdviceContext = Pick<AdviceRequest, 'task_id' | 'image_id' | 'model_id'>
export function adviceSourceKey({
  task_id,
  image_id,
  model_id,
  target,
}: Omit<AdviceRequest, 'mode'>) {
  const version = target.source === 'raw' ? target.raw_version : target.revision_id
  return [task_id, image_id, model_id, target.source, version].join('/')
}
function resource(value: string) {
  return /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value) ? value : invalidResponse()
}
export function matchesAdviceContext(detail: AdviceDetail, context: AdviceContext) {
  return (
    detail.task_id === context.task_id &&
    detail.image_id === context.image_id &&
    detail.model_id === context.model_id
  )
}
export function matchesAdviceTarget(detail: AdviceDetail, request: AdviceRequest) {
  if (!matchesAdviceContext(detail, request) || detail.requested_mode !== (request.mode ?? 'local'))
    return false
  return request.target.source === 'raw'
    ? detail.target.source === 'raw' && detail.target.raw_version === request.target.raw_version
    : detail.target.source === 'reviewed' &&
        detail.target.revision_id === request.target.revision_id
}
export function createAdviceApi(client: Pick<ApiClient, 'request'>) {
  return {
    submit(body: AdviceRequest, key: string, signal?: AbortSignal) {
      return client.request('/advice', {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode: (value) => decodeSchema('AdviceAccepted', value),
      })
    },
    detail(id: string, signal?: AbortSignal) {
      return client.request(`/advice/${resource(id)}`, {
        signal,
        decode(value) {
          const result = decodeSchema('AdviceDetail', value)
          return result.advice_id === id ? result : invalidResponse()
        },
      })
    },
    list(context: AdviceContext, page: number, signal?: AbortSignal) {
      return client.request('/advice', {
        query: {
          task_id: resource(context.task_id),
          image_id: resource(context.image_id),
          model_id: resource(context.model_id),
          page,
          page_size: 20,
        },
        signal,
        decode(value) {
          const result = decodeSchema('Page_AdviceDetail_', value)
          if (
            result.page !== page ||
            result.page_size !== 20 ||
            result.items.length > 20 ||
            result.items.some((item) => !matchesAdviceContext(item, context)) ||
            new Set(result.items.map((item) => item.advice_id)).size !== result.items.length
          )
            return invalidResponse()
          return result
        },
      })
    },
  }
}
