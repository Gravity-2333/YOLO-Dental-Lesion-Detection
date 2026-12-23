import { ApiFailure } from '@/shared/api/errors'
import { contentKey, documentFromSeed } from './reviewDocument'
import { optionalVersion, sameContent, type FormalResult } from './reviewCommitChecks'
import type { ReviewApi, DraftState } from './reviewApi'
import type { ReviewLifecycleApi, RecoverySource } from './reviewLifecycleApi'
import type { ReviewDocument } from './types'
import type { ReviewEditor } from './reviewCommands'
import type { DraftSynchronizer } from './draftSynchronizer'

export type ReviewDraftBinding = Readonly<{ editor: ReviewEditor; sync: DraftSynchronizer }>
export type DiscardedDraft = Awaited<ReturnType<ReviewLifecycleApi['discarded']>>
export type LifecycleJob = Readonly<{
  action: 'discard' | 'restore'
  binding: ReviewDraftBinding
  document: ReviewDocument
  baseline: ReviewDocument
  revision: number
  baseRevision: string | null
  epoch: number
  generation: number
  trash: DiscardedDraft | null
}>
export function lifecycleConflict(): never {
  throw new ApiFailure('http', 'revision_conflict', 409)
}
export function sameDocument(left: ReviewDocument, right: ReviewDocument) {
  return contentKey(left) === contentKey(right)
}
export function targetDocument(api: ReviewApi, job: LifecycleJob) {
  if (job.action === 'discard') return job.baseline
  if (!job.trash) return lifecycleConflict()
  return documentFromSeed(api.original, job.trash.draft)
}
export function checkLifecycleDraft(api: ReviewApi, job: LifecycleJob, draft: DraftState) {
  if (
    draft.draft_revision !== job.revision + 1 ||
    draft.base_revision_id !== job.baseRevision ||
    !sameContent(api, draft, targetDocument(api, job))
  )
    lifecycleConflict()
}
export function checkRecovery(job: LifecycleJob, source: RecoverySource) {
  if (
    !job.trash ||
    source.raw_version !== job.document.raw_version ||
    source.snapshot_id !== job.trash.snapshot_id ||
    source.source_draft_revision !== job.trash.draft.draft_revision ||
    source.source_base_revision_id !== job.trash.draft.base_revision_id ||
    source.from_older_version !== (source.source_base_revision_id !== job.baseRevision)
  )
    lifecycleConflict()
}
function checkFormal(api: ReviewApi, job: LifecycleJob, formal: FormalResult | null) {
  if (
    (formal?.revision.revision_id ?? null) !== job.baseRevision ||
    (formal && !sameContent(api, formal, job.baseline))
  )
    lifecycleConflict()
}

/** A read-only reconciliation. Calling it never retries a mutation. */
export async function readLifecycleOutcome(
  api: ReviewApi,
  lifecycle: ReviewLifecycleApi,
  job: LifecycleJob,
  signal: AbortSignal,
): Promise<
  { state: 'applied'; draft: DraftState; source: RecoverySource | null } | { state: 'not-applied' }
> {
  const [draft, formal, trash, source] = await Promise.all([
    optionalVersion(api.draft(signal)),
    optionalVersion(api.formal(signal)),
    optionalVersion(lifecycle.discarded(signal)),
    job.action === 'restore'
      ? optionalVersion(lifecycle.recoverySource(signal))
      : Promise.resolve(null),
  ])
  checkFormal(api, job, formal)
  if (!draft) return lifecycleConflict()
  if (
    draft.draft_revision === job.revision &&
    draft.base_revision_id === job.baseRevision &&
    sameContent(api, draft, job.document)
  ) {
    if (
      job.action === 'restore' &&
      (!trash ||
        trash.snapshot_id !== job.trash?.snapshot_id ||
        trash.draft.draft_revision !== job.trash?.draft.draft_revision ||
        trash.draft.base_revision_id !== job.trash?.draft.base_revision_id ||
        !sameContent(api, trash.draft, targetDocument(api, job)))
    )
      lifecycleConflict()
    return { state: 'not-applied' }
  }
  checkLifecycleDraft(api, job, draft)
  if (job.action === 'discard') {
    if (
      !trash ||
      trash.draft.draft_revision !== job.revision ||
      trash.draft.base_revision_id !== job.baseRevision ||
      !sameContent(api, trash.draft, job.document)
    )
      lifecycleConflict()
  } else {
    if (trash || !source) return lifecycleConflict()
    checkRecovery(job, source)
  }
  return { state: 'applied', draft, source }
}
