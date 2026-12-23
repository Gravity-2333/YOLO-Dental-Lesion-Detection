import {
  computed,
  onScopeDispose,
  readonly,
  shallowRef,
  watch,
  type Ref,
  type ShallowRef,
} from 'vue'
import { ApiFailure, asApiFailure } from '@/shared/api/errors'
import { contentKey, originalDocument } from './reviewDocument'
import {
  createDraftSynchronizer,
  type DraftSynchronizer,
  type SyncAccess,
} from './draftSynchronizer'
import type { ReviewApi, DraftState } from './reviewApi'
import type { ReviewEditor } from './reviewCommands'
import {
  checkAccepted,
  matchesAccess,
  optionalVersion,
  sameContent,
  type FormalResult,
  type Submission,
} from './reviewCommitChecks'

type Phase =
  | 'idle'
  | 'synchronizing'
  | 'submitting'
  | 'saved'
  | 'sync-blocked'
  | 'failed'
  | 'uncertain'
  | 'committed-unconfirmed'
  | 'conflict'
  | 'stale'
  | 'disposed'

export function useReviewSubmission(options: {
  api: ReviewApi
  editor: ReviewEditor
  sync: ShallowRef<DraftSynchronizer>
  access: Readonly<Ref<SyncAccess>>
  formal: ShallowRef<FormalResult | null>
  syncChanged?: () => void
  // A composing session owns sync instances across child-scope replacement.
  disposeBinding?: boolean
}) {
  const { api, editor } = options
  function validContext(binding: DraftSynchronizer) {
    return (
      editor.snapshot().raw_version === api.original.raw_version &&
      binding.state().rawVersion === api.original.raw_version
    )
  }
  if (!validContext(options.sync.value)) throw new ApiFailure('client', 'invalid_review_context')
  const phase = shallowRef<Phase>('idle'),
    error = shallowRef<ApiFailure | null>(null)
  const busy = shallowRef(false)
  let pending: Submission | null = null,
    accepted: FormalResult | null = null
  let operation: Promise<boolean> | null = null,
    request: AbortController | null = null
  let lifetime = 0
  const locked = computed(
    () => busy.value || pending !== null || phase.value === 'stale' || phase.value === 'disposed',
  )
  function stop(next: 'stale' | 'disposed') {
    if (phase.value === 'disposed') return
    lifetime++
    request?.abort()
    request = null
    operation = null
    if (next !== 'disposed' || options.disposeBinding !== false) options.sync.value.invalidate()
    busy.value = false
    phase.value = next
  }
  function current(job: Submission, token: number) {
    if (token !== lifetime || phase.value === 'disposed' || phase.value === 'stale') return false
    if (
      !validContext(job.binding) ||
      !matchesAccess(job, options.access.value) ||
      job.binding !== options.sync.value
    ) {
      error.value = new ApiFailure('client', 'lease_conflict')
      stop('stale')
      return false
    }
    return true
  }
  function failure(cause: unknown) {
    error.value = asApiFailure(cause)
    if (
      error.value.status === 401 ||
      error.value.status === 403 ||
      error.value.code === 'lease_conflict'
    )
      stop('stale')
    else if (error.value.status === 409) phase.value = 'conflict'
    else if (accepted) phase.value = 'committed-unconfirmed'
    else if (
      ['network', 'timeout', 'protocol', 'cancelled'].includes(error.value.kind) ||
      (error.value.status !== null && error.value.status >= 500)
    )
      phase.value = 'uncertain'
    else phase.value = 'failed'
  }
  function bind(job: Submission, formal: FormalResult, draft: DraftState) {
    checkAccepted(api, job, formal, draft)
    const next = createDraftSynchronizer({
      api,
      editor,
      initial: draft,
      access: () => options.access.value,
      changed: options.syncChanged,
    })
    job.binding.dispose()
    pending = null
    accepted = null
    options.sync.value = next
    options.formal.value = formal
    phase.value = 'saved'
    error.value = null
    if (editor.dirty()) next.notify()
  }
  async function perform(job: Submission, token: number, signal: AbortSignal) {
    if (!current(job, token)) return false
    phase.value = 'submitting'
    const formal = await api.commit(
      { expected_draft_revision: job.revision, epoch: job.epoch },
      signal,
    )
    if (!current(job, token)) return false
    if (!sameContent(api, formal, job.document))
      throw new ApiFailure('protocol', 'invalid_response')
    accepted = formal
    options.formal.value = formal
    const draft = await api.draft(signal)
    if (!current(job, token)) return false
    bind(job, formal, draft)
    return true
  }
  function run(action: (token: number, signal: AbortSignal) => Promise<boolean>) {
    if (operation) return operation
    const token = lifetime
    request = new AbortController()
    const signal = request.signal
    busy.value = true
    const task = Promise.resolve().then(async () => {
      try {
        return await action(token, signal)
      } catch (cause) {
        if (token === lifetime && phase.value !== 'disposed' && phase.value !== 'stale')
          failure(cause)
        return false
      } finally {
        if (token === lifetime) {
          busy.value = false
          operation = null
          request = null
        }
      }
    })
    operation = task
    return task
  }
  async function submitCurrent(token: number, signal: AbortSignal) {
    const access = { ...options.access.value },
      binding = options.sync.value
    if (!validContext(binding)) throw new ApiFailure('client', 'invalid_review_context')
    if (
      !access.canWrite ||
      access.epoch === null ||
      !Number.isSafeInteger(access.epoch) ||
      access.epoch < 1
    ) {
      error.value = new ApiFailure('client', 'lease_conflict')
      stop('stale')
      return false
    }
    phase.value = 'synchronizing'
    error.value = null
    if (!(await binding.flush())) {
      if (token === lifetime) {
        if (binding.state().phase === 'stale' || binding.state().phase === 'disposed') {
          error.value = new ApiFailure('client', 'lease_conflict')
          stop('stale')
        } else {
          phase.value = 'sync-blocked'
          error.value = binding.state().error
        }
      }
      return false
    }
    const job: Submission = Object.freeze({
      document: editor.snapshot(),
      revision: binding.state().revision,
      baseRevision: binding.state().baseRevision,
      epoch: access.epoch,
      generation: access.generation,
      binding,
    })
    if (!current(job, token)) return false
    if (
      job.revision < 1 ||
      (job.baseRevision === null &&
        contentKey(job.document) === contentKey(originalDocument(api.original)))
    ) {
      phase.value = 'idle'
      error.value = new ApiFailure('client', 'review_no_changes')
      return false
    }
    pending = job
    accepted = null
    // No completed or unexpected edit may schedule another draft write during commit.
    binding.invalidate()
    return perform(job, token, signal)
  }
  function submit() {
    if (operation) return operation
    if (pending || phase.value === 'stale' || phase.value === 'disposed')
      return Promise.resolve(false)
    return run(submitCurrent)
  }
  function retry() {
    if (operation) return operation
    if (['stale', 'disposed', 'conflict'].includes(phase.value)) return Promise.resolve(false)
    return run(async (token, signal) => {
      const job = pending
      if (!job) {
        if (!(await options.sync.value.retry())) {
          phase.value = 'sync-blocked'
          return false
        }
        return submitCurrent(token, signal)
      }
      if (!current(job, token)) return false
      const [formal, draft] = await Promise.all([
        optionalVersion(api.formal(signal)),
        optionalVersion(api.draft(signal)),
      ])
      if (!current(job, token)) return false
      if (!draft) throw new ApiFailure('http', 'revision_conflict', 409)
      if (
        formal &&
        sameContent(api, formal, job.document) &&
        draft.base_revision_id === formal.revision.revision_id
      ) {
        if (accepted && accepted.revision.revision_id !== formal.revision.revision_id)
          throw new ApiFailure('http', 'revision_conflict', 409)
        bind(job, formal, draft)
        return true
      }
      if (
        accepted ||
        draft.draft_revision !== job.revision ||
        draft.base_revision_id !== job.baseRevision ||
        !sameContent(api, draft, job.document)
      )
        throw new ApiFailure('http', 'revision_conflict', 409)
      return perform(job, token, signal)
    })
  }
  async function prepareLeave() {
    if (operation || pending) return false
    const state = options.sync.value.state()
    if (!state.dirty && !state.hasUnconfirmedWrite && !state.inFlight) return true
    return options.sync.value.flush()
  }
  watch(
    () => [
      options.access.value.generation,
      options.access.value.epoch,
      options.access.value.canWrite,
    ],
    () => {
      if (pending && !matchesAccess(pending, options.access.value)) {
        error.value = new ApiFailure('client', 'lease_conflict')
        stop('stale')
      }
    },
  )
  onScopeDispose(() => {
    stop('disposed')
    if (options.disposeBinding !== false) options.sync.value.dispose()
  })
  return {
    phase: readonly(phase),
    error: readonly(error),
    busy: readonly(busy),
    locked,
    submit,
    retry,
    prepareLeave,
  }
}
