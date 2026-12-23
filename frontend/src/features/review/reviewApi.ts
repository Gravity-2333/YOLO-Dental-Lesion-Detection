import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { ApiFailure } from '@/shared/api/errors'
import { invalidResponse } from '@/shared/api/validation'
import { documentFromSeed, prepareOriginal, validateDocument } from './reviewDocument'
import type { Immutable, RawResult } from './types'

export type DraftState = components['schemas']['DraftState']
export type SyncRequest = Immutable<components['schemas']['DraftSyncRequest']>
export type CommitRequest = components['schemas']['ReviewCommitRequest']

function resource(value: string) {
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value)) return invalidResponse()
  return value
}
export function createReviewApi(client: Pick<ApiClient, 'request'>, result: RawResult) {
  const original = prepareOriginal(result)
  const route = `/reviews/${resource(original.task_id)}/${resource(original.image_id)}/${resource(original.model_id)}`
  function draft(value: unknown) {
    const checked = decodeSchema('DraftState', value)
    documentFromSeed(original, checked)
    return checked
  }
  function formal(value: unknown) {
    const checked = decodeSchema('FormalResult', value)
    documentFromSeed(original, checked)
    return checked
  }
  return Object.freeze({
    original,
    draft(signal?: AbortSignal) {
      return client.request(`${route}/draft`, { signal, decode: draft })
    },
    formal(signal?: AbortSignal) {
      return client.request(`${route}/formal`, { signal, decode: formal })
    },
    sync(body: SyncRequest, signal?: AbortSignal) {
      if (
        !Number.isSafeInteger(body.expected_draft_revision) ||
        body.expected_draft_revision < 0 ||
        !Number.isSafeInteger(body.epoch) ||
        body.epoch < 1
      )
        throw new ApiFailure('client', 'invalid_request')
      try {
        validateDocument(original, {
          raw_version: body.raw_version,
          boxes: body.boxes,
          all_confirmed: body.all_confirmed ?? false,
        })
      } catch {
        throw new ApiFailure('client', 'invalid_request')
      }
      return client.request(`${route}/draft`, {
        method: 'PUT',
        protection: 'lease',
        body,
        signal,
        decode: draft,
      })
    },
    commit(body: CommitRequest, signal?: AbortSignal) {
      if (
        !Number.isSafeInteger(body.expected_draft_revision) ||
        body.expected_draft_revision < 0 ||
        !Number.isSafeInteger(body.epoch) ||
        body.epoch < 1
      )
        throw new ApiFailure('client', 'invalid_request')
      return client.request(`${route}/commit`, {
        method: 'POST',
        protection: 'lease',
        body,
        signal,
        decode: formal,
      })
    },
  })
}
export type ReviewApi = ReturnType<typeof createReviewApi>
