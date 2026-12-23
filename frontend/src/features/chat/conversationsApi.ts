import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
export type ConversationDetail = components['schemas']['ConversationDetail']
export type ConversationSummary = components['schemas']['ConversationSummary']
export type LegacyConversationSummary = components['schemas']['LegacyConversationSummary']
export type LegacyConversationDetail = components['schemas']['LegacyConversationDetail']
export type ConversationRename = components['schemas']['ConversationRename']
export type LegacyConversationRename = components['schemas']['LegacyConversationRename']
export type AnyConversationDetail = ConversationDetail | LegacyConversationDetail
export type LifecycleSource =
  | Pick<
      LegacyConversationSummary,
      'capability' | 'record_key' | 'patient_id' | 'lifecycle_revision'
    >
  | Pick<
      ConversationSummary,
      | 'capability'
      | 'conversation_id'
      | 'patient_id'
      | 'lifecycle_revision'
      | 'revision'
      | 'task_id'
      | 'image_id'
      | 'model_id'
      | 'raw_version'
      | 'target'
      | 'advice_id'
    >
export function lifecycleSource(detail: AnyConversationDetail): LifecycleSource {
  const common = { patient_id: detail.patient_id, lifecycle_revision: detail.lifecycle_revision }
  if (detail.capability === 'legacy_unbound')
    return { ...common, capability: 'legacy_unbound', record_key: detail.record_key }
  return {
    ...common,
    capability: 'version_context',
    conversation_id: detail.conversation_id,
    revision: detail.revision,
    task_id: detail.task_id,
    image_id: detail.image_id,
    model_id: detail.model_id,
    raw_version: detail.raw_version,
    target: { ...detail.target },
    advice_id: detail.advice_id,
  }
}
function resource(value: string) {
  return /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value) ? value : invalidResponse()
}
export function createConversationsApi(client: Pick<ApiClient, 'request'>) {
  return {
    lifecycle(expected: LifecycleSource, trashed: boolean, key: string, signal?: AbortSignal) {
      const legacy = expected.capability === 'legacy_unbound'
      const id = legacy ? expected.record_key : expected.conversation_id
      const body = {
        expected_lifecycle_revision: expected.lifecycle_revision ?? 0,
        trashed,
        ...(!legacy ? { expected_revision: expected.revision } : {}),
      }
      return client.request(`/conversations/${legacy ? 'legacy/' : ''}${resource(id)}/lifecycle`, {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        query: legacy ? { patient_id: resource(expected.patient_id) } : undefined,
        decode(value): AnyConversationDetail {
          if (legacy) {
            const result = decodeSchema('LegacyConversationLifecycleChanged', value)
            if (
              result.source_record_key !== id ||
              result.conversation.patient_id !== expected.patient_id ||
              (result.conversation.lifecycle_revision ?? 0) < (expected.lifecycle_revision ?? 0)
            )
              return invalidResponse()
            return result.conversation
          }
          const result = decodeSchema('ConversationDetail', value)
          if (
            result.conversation_id !== id ||
            result.patient_id !== expected.patient_id ||
            result.task_id !== expected.task_id ||
            result.image_id !== expected.image_id ||
            result.model_id !== expected.model_id ||
            result.raw_version !== expected.raw_version ||
            result.revision < expected.revision ||
            (result.advice_id ?? null) !== (expected.advice_id ?? null) ||
            (result.lifecycle_revision ?? 0) < (expected.lifecycle_revision ?? 0) ||
            (expected.target.source === 'raw'
              ? result.target.source !== 'raw' ||
                result.target.raw_version !== expected.target.raw_version
              : result.target.source !== 'reviewed' ||
                result.target.revision_id !== expected.target.revision_id)
          )
            return invalidResponse()
          return result
        },
      })
    },
    legacyRename(
      expected: LegacyConversationSummary,
      body: LegacyConversationRename,
      key: string,
      signal?: AbortSignal,
    ) {
      return client.request(`/conversations/legacy/${resource(expected.record_key)}/title`, {
        method: 'POST',
        protection: 'lease',
        query: { patient_id: resource(expected.patient_id) },
        body,
        idempotencyKey: key,
        signal,
        decode(value) {
          const result = decodeSchema('LegacyConversationRenamed', value)
          return result.source_record_key === expected.record_key &&
            result.conversation.patient_id === expected.patient_id
            ? result.conversation
            : invalidResponse()
        },
      })
    },
    rename(
      expected: ConversationSummary,
      body: ConversationRename,
      key: string,
      signal?: AbortSignal,
    ) {
      return client.request(`/conversations/${resource(expected.conversation_id)}/title`, {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode(value) {
          const result = decodeSchema('ConversationDetail', value)
          if (
            result.conversation_id !== expected.conversation_id ||
            result.patient_id !== expected.patient_id ||
            result.task_id !== expected.task_id ||
            result.image_id !== expected.image_id ||
            result.model_id !== expected.model_id ||
            result.raw_version !== expected.raw_version ||
            result.revision < expected.revision ||
            (result.advice_id ?? null) !== (expected.advice_id ?? null)
          )
            return invalidResponse()
          if (
            expected.target.source === 'raw'
              ? result.target.source !== 'raw' ||
                result.target.raw_version !== expected.target.raw_version
              : result.target.source !== 'reviewed' ||
                result.target.revision_id !== expected.target.revision_id
          )
            return invalidResponse()
          return result
        },
      })
    },
    legacyList(
      patientId: string,
      page: number,
      keyword: string,
      signal?: AbortSignal,
      trashed = false,
    ) {
      return client.request('/conversations/legacy', {
        query: { patient_id: resource(patientId), page, page_size: 20, keyword, trashed },
        signal,
        decode(value) {
          const result = decodeSchema('Page_LegacyConversationSummary_', value)
          if (
            result.page !== page ||
            result.page_size !== 20 ||
            result.items.length > 20 ||
            result.items.some(
              (item) =>
                item.patient_id !== patientId ||
                ((item.lifecycle_state ?? 'active') === 'trashed') !== trashed,
            ) ||
            new Set(result.items.map((item) => item.record_key)).size !== result.items.length
          )
            return invalidResponse()
          return result
        },
      })
    },
    legacyDetail(item: LegacyConversationSummary, signal?: AbortSignal) {
      return client.request(`/conversations/legacy/${resource(item.record_key)}`, {
        query: { patient_id: resource(item.patient_id) },
        signal,
        decode(value) {
          const result = decodeSchema('LegacyConversationDetail', value)
          return result.record_key === item.record_key && result.patient_id === item.patient_id
            ? result
            : invalidResponse()
        },
      })
    },
    list(page: number, patientId?: string, signal?: AbortSignal, keyword = '', trashed = false) {
      return client.request('/conversations', {
        query: {
          page,
          page_size: 20,
          patient_id: patientId ? resource(patientId) : undefined,
          keyword,
          trashed,
        },
        signal,
        decode(value) {
          const result = decodeSchema('Page_ConversationSummary_', value)
          if (
            result.page !== page ||
            result.page_size !== 20 ||
            result.items.length > 20 ||
            result.items.some(
              (item) => ((item.lifecycle_state ?? 'active') === 'trashed') !== trashed,
            ) ||
            new Set(result.items.map((item) => item.conversation_id)).size !==
              result.items.length ||
            (patientId && result.items.some((item) => item.patient_id !== patientId))
          )
            return invalidResponse()
          return result
        },
      })
    },
    detail(expected: ConversationSummary, signal?: AbortSignal) {
      return client.request(`/conversations/${resource(expected.conversation_id)}`, {
        signal,
        decode(value) {
          const result = decodeSchema('ConversationDetail', value)
          if (
            result.conversation_id !== expected.conversation_id ||
            result.patient_id !== expected.patient_id ||
            result.task_id !== expected.task_id ||
            result.image_id !== expected.image_id ||
            result.model_id !== expected.model_id ||
            result.raw_version !== expected.raw_version ||
            result.revision < expected.revision ||
            (result.advice_id ?? null) !== (expected.advice_id ?? null)
          )
            return invalidResponse()
          if (
            expected.target.source === 'raw'
              ? result.target.source !== 'raw' ||
                result.target.raw_version !== expected.target.raw_version
              : result.target.source !== 'reviewed' ||
                result.target.revision_id !== expected.target.revision_id
          )
            return invalidResponse()
          return result
        },
      })
    },
  }
}
