import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { ApiFailure } from '@/shared/api/errors'
import { invalidResponse } from '@/shared/api/validation'
import { documentFromSeed, prepareOriginal } from './reviewDocument'
import type { RawResult } from './types'
import type { CommitRequest } from './reviewApi'

export type RestoreRequest = components['schemas']['DraftRestoreRequest']
export type RecoverySource = components['schemas']['DraftRecoverySource']

function resource(value: string) {
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value)) return invalidResponse()
  return value
}
function checkWrite(body: CommitRequest) {
  if (
    !Number.isSafeInteger(body.expected_draft_revision) ||
    body.expected_draft_revision < 0 ||
    !Number.isSafeInteger(body.epoch) ||
    body.epoch < 1
  )
    throw new ApiFailure('client', 'invalid_request')
}

/** Data transport only: caller owns confirmation, context lifetime and explicit read-back. */
export function createReviewLifecycleApi(client: Pick<ApiClient, 'request'>, result: RawResult) {
  const original = prepareOriginal(result)
  const route = `/reviews/${resource(original.task_id)}/${resource(original.image_id)}/${resource(original.model_id)}/draft`
  function draft(value: unknown) {
    const checked = decodeSchema('DraftState', value)
    documentFromSeed(original, checked)
    return checked
  }
  function source(value: unknown) {
    const checked = decodeSchema('DraftRecoverySource', value)
    if (checked.raw_version !== original.raw_version) return invalidResponse()
    return checked
  }
  return Object.freeze({
    original,
    discarded(signal?: AbortSignal) {
      return client.request(`${route}/discarded`, {
        signal,
        decode(value) {
          const checked = decodeSchema('DiscardedDraft', value)
          draft(checked.draft)
          return checked
        },
      })
    },
    recoverySource(signal?: AbortSignal) {
      return client.request(`${route}/recovery-source`, { signal, decode: source })
    },
    discard(body: CommitRequest, signal?: AbortSignal) {
      checkWrite(body)
      const command = Object.freeze({
        expected_draft_revision: body.expected_draft_revision,
        epoch: body.epoch,
      })
      return client.request(`${route}/discard`, {
        method: 'POST',
        protection: 'lease',
        body: command,
        signal,
        decode(value) {
          const checked = draft(value)
          if (checked.draft_revision !== command.expected_draft_revision + 1)
            return invalidResponse()
          return checked
        },
      })
    },
    restore(body: RestoreRequest, signal?: AbortSignal) {
      checkWrite(body)
      if (
        typeof body.snapshot_id !== 'string' ||
        !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(body.snapshot_id)
      )
        throw new ApiFailure('client', 'invalid_request')
      const command = Object.freeze({
        expected_draft_revision: body.expected_draft_revision,
        epoch: body.epoch,
        snapshot_id: body.snapshot_id,
      })
      return client.request(`${route}/restore`, {
        method: 'POST',
        protection: 'lease',
        body: command,
        signal,
        decode(value) {
          const checked = decodeSchema('RestoredDraft', value)
          draft(checked.draft)
          source(checked.source)
          if (
            checked.draft.draft_revision !== command.expected_draft_revision + 1 ||
            checked.source.snapshot_id !== command.snapshot_id ||
            checked.source.from_older_version !==
              (checked.source.source_base_revision_id !== checked.draft.base_revision_id)
          )
            return invalidResponse()
          return checked
        },
      })
    },
  })
}
export type ReviewLifecycleApi = ReturnType<typeof createReviewLifecycleApi>
