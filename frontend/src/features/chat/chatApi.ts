import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
import type { ConversationSummary } from './conversationsApi'

export type RewriteRequest = components['schemas']['ConversationRewrite']
export type MessageHistory = components['schemas']['ConversationHistory']
export type ChatSend = components['schemas']['ConversationSend']
export type ConversationCreate = components['schemas']['ConversationCreate']
export type BranchRequest = components['schemas']['ConversationBranch']
export function createChatApi(client: Pick<ApiClient, 'request'>) {
  return {
    history(conversation: string, revision: number, signal?: AbortSignal) {
      return client.request(
        `/conversations/${encodeURIComponent(conversation)}/message-history/${revision}`,
        {
          signal,
          decode(value) {
            const result = decodeSchema('ConversationHistory', value)
            if (
              result.conversation_id !== conversation ||
              result.revision !== revision ||
              result.message_count !== result.messages.length
            )
              return invalidResponse()
            return result
          },
        },
      )
    },
    rewrite(conversation: string, body: RewriteRequest, key: string, signal?: AbortSignal) {
      return client.request(`/conversations/${encodeURIComponent(conversation)}/rewrite`, {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode(value) {
          const result = decodeSchema('ChatAccepted', value)
          if (
            result.conversation_id !== conversation ||
            result.revision < result.generation.accepted_revision ||
            result.generation.accepted_revision !== body.expected_revision + 1
          )
            return invalidResponse()
          return result
        },
      })
    },
    branch(expected: ConversationSummary, body: BranchRequest, key: string, signal?: AbortSignal) {
      return client.request(
        `/conversations/${encodeURIComponent(expected.conversation_id)}/branches`,
        {
          method: 'POST',
          protection: 'lease',
          body,
          idempotencyKey: key,
          signal,
          decode(value) {
            const result = decodeSchema('ConversationDetail', value)
            if (
              result.conversation_id === expected.conversation_id ||
              result.patient_id !== expected.patient_id ||
              result.task_id !== expected.task_id ||
              result.image_id !== expected.image_id ||
              result.model_id !== expected.model_id ||
              result.raw_version !== expected.raw_version ||
              (result.advice_id ?? null) !== (expected.advice_id ?? null) ||
              result.branch_origin?.conversation_id !== expected.conversation_id ||
              result.branch_origin.revision !== body.expected_revision ||
              result.branch_origin.message_index !== body.message_index ||
              (expected.target.source === 'raw'
                ? result.target.source !== 'raw' ||
                  result.target.raw_version !== expected.target.raw_version
                : result.target.source !== 'reviewed' ||
                  result.target.revision_id !== expected.target.revision_id)
            )
              return invalidResponse()
            return result
          },
        },
      )
    },
    create(body: ConversationCreate, key: string, signal?: AbortSignal) {
      return client.request('/conversations', {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode(value) {
          const result = decodeSchema('ConversationDetail', value)
          if (
            result.task_id !== body.task_id ||
            result.image_id !== body.image_id ||
            result.model_id !== body.model_id ||
            (result.advice_id ?? null) !== (body.advice_id ?? null) ||
            (body.target.source === 'raw'
              ? result.target.source !== 'raw' ||
                result.target.raw_version !== body.target.raw_version
              : result.target.source !== 'reviewed' ||
                result.target.revision_id !== body.target.revision_id)
          )
            return invalidResponse()
          return result
        },
      })
    },
    send(conversation: string, body: ChatSend, key: string, signal?: AbortSignal) {
      return client.request(`/conversations/${encodeURIComponent(conversation)}/messages`, {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode(value) {
          const result = decodeSchema('ChatAccepted', value)
          if (
            result.conversation_id !== conversation ||
            result.revision < result.generation.accepted_revision ||
            result.generation.accepted_revision !== body.expected_revision + 1
          )
            return invalidResponse()
          return result
        },
      })
    },
    cancel(conversation: string, generation: string, signal?: AbortSignal) {
      return client.request(
        `/conversations/${encodeURIComponent(conversation)}/generations/${encodeURIComponent(generation)}/cancel`,
        {
          method: 'POST',
          protection: 'lease',
          signal,
          decode(value) {
            const result = decodeSchema('ChatAccepted', value)
            if (
              result.conversation_id !== conversation ||
              result.generation.generation_id !== generation
            )
              return invalidResponse()
            return result
          },
        },
      )
    },
  }
}
