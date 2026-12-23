import { ApiFailure } from '@/shared/api/errors'
import { contentKey, documentFromSeed } from './reviewDocument'
import type { DraftState, ReviewApi } from './reviewApi'
import type { ReviewDocument, ReviewSeed } from './types'
import type { DraftSynchronizer, SyncAccess } from './draftSynchronizer'

export type FormalResult = Extract<ReviewSeed, { revision: unknown }>
export type Submission = Readonly<{
  document: ReviewDocument
  revision: number
  baseRevision: string | null
  epoch: number
  generation: number
  binding: DraftSynchronizer
}>
export function sameContent(api: ReviewApi, seed: ReviewSeed, expected: ReviewDocument) {
  return contentKey(documentFromSeed(api.original, seed)) === contentKey(expected)
}
export function matchesAccess(job: Submission, access: SyncAccess) {
  return access.canWrite && access.epoch === job.epoch && access.generation === job.generation
}
export function checkAccepted(
  api: ReviewApi,
  job: Submission,
  formal: FormalResult,
  draft: DraftState,
) {
  if (
    !sameContent(api, formal, job.document) ||
    !sameContent(api, draft, job.document) ||
    draft.draft_revision !== job.revision ||
    draft.base_revision_id !== formal.revision.revision_id
  )
    throw new ApiFailure('http', 'revision_conflict', 409)
}
export async function optionalVersion<T>(promise: Promise<T>): Promise<T | null> {
  try {
    return await promise
  } catch (error) {
    if (error instanceof ApiFailure && error.kind === 'http' && error.status === 404) return null
    throw error
  }
}
