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
import { createReviewEditor } from './reviewCommands'
import { documentFromSeed } from './reviewDocument'
import { createDraftSynchronizer, type SyncAccess } from './draftSynchronizer'
import { optionalVersion } from './reviewCommitChecks'
import type { DraftState, ReviewApi } from './reviewApi'
import type { ReviewLifecycleApi, RecoverySource } from './reviewLifecycleApi'
import {
  checkLifecycleDraft,
  checkRecovery,
  lifecycleConflict,
  readLifecycleOutcome,
  sameDocument,
  type LifecycleJob,
  type ReviewDraftBinding,
} from './reviewLifecycleChecks'

type Phase =
  | 'idle'
  | 'synchronizing'
  | 'writing'
  | 'checking'
  | 'saved'
  | 'sync-blocked'
  | 'uncertain'
  | 'not-applied'
  | 'conflict'
  | 'failed'
  | 'stale'
  | 'disposed'

export function createReviewDraftBinding(
  api: ReviewApi,
  initial: DraftState | undefined,
  access: () => SyncAccess,
  changed?: () => void,
): ReviewDraftBinding {
  const editor = createReviewEditor(
    {
      ...api.original,
      predictions: api.original.predictions.map((p) => ({ ...p })),
    },
    initial,
  )
  const sync = createDraftSynchronizer({ api, initial, editor, access, changed })
  return Object.freeze({ editor, sync })
}

export function useReviewLifecycle(options: {
  api: ReviewApi
  lifecycle: ReviewLifecycleApi
  binding: ShallowRef<ReviewDraftBinding>
  access: Readonly<Ref<SyncAccess>>
  syncChanged?: () => void
  // A composing session owns sync instances across child-scope replacement.
  disposeBinding?: boolean
}) {
  const { api, lifecycle } = options
  let owned = options.binding.value
  function valid(binding: ReviewDraftBinding) {
    return (
      binding.editor.snapshot().raw_version === api.original.raw_version &&
      binding.sync.state().rawVersion === api.original.raw_version &&
      JSON.stringify(api.original) === JSON.stringify(lifecycle.original)
    )
  }
  if (!valid(owned)) throw new ApiFailure('client', 'invalid_review_context')
  const phase = shallowRef<Phase>('idle'),
    error = shallowRef<ApiFailure | null>(null)
  const source = shallowRef<RecoverySource | null>(null),
    busy = shallowRef(false)
  let pending: LifecycleJob | null = null,
    acknowledged = false
  let operation: Promise<boolean> | null = null,
    request: AbortController | null = null,
    lifetime = 0
  const locked = computed(
    () =>
      busy.value ||
      pending !== null ||
      !options.access.value.canWrite ||
      ['stale', 'disposed'].includes(phase.value),
  )
  function stop(next: 'stale' | 'disposed') {
    if (phase.value === 'disposed') return
    ++lifetime
    request?.abort()
    request = null
    operation = null
    busy.value = false
    if (next !== 'disposed' || options.disposeBinding !== false) owned.sync.invalidate()
    phase.value = next
  }
  function current(job: LifecycleJob, token: number) {
    if (token !== lifetime || ['stale', 'disposed'].includes(phase.value)) return false
    const access = options.access.value
    if (
      !valid(job.binding) ||
      options.binding.value !== job.binding ||
      !access.canWrite ||
      access.generation !== job.generation ||
      access.epoch !== job.epoch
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
    else if (
      pending &&
      (['network', 'timeout', 'cancelled', 'protocol'].includes(error.value.kind) ||
        (error.value.status !== null && error.value.status >= 500))
    )
      phase.value = 'uncertain'
    else phase.value = 'failed'
  }
  function run(action: (token: number, signal: AbortSignal) => Promise<boolean>) {
    if (operation) return operation
    const token = lifetime
    request = new AbortController()
    const signal = request.signal
    busy.value = true
    operation = Promise.resolve().then(async () => {
      try {
        return await action(token, signal)
      } catch (cause) {
        if (token === lifetime && !['stale', 'disposed'].includes(phase.value)) failure(cause)
        return false
      } finally {
        if (token === lifetime) {
          busy.value = false
          operation = null
          request = null
        }
      }
    })
    return operation
  }
  function bind(job: LifecycleJob, draft: DraftState, recovered: RecoverySource | null) {
    // An unexpected edit while controls were locked is retained, never silently overwritten.
    if (!sameDocument(job.binding.editor.snapshot(), job.document)) lifecycleConflict()
    const next = createReviewDraftBinding(
      api,
      draft,
      () => options.access.value,
      options.syncChanged,
    )
    job.binding.sync.dispose()
    owned = next
    options.binding.value = next
    pending = null
    acknowledged = false
    source.value = recovered
    error.value = null
    phase.value = 'saved'
  }
  async function checkJob(job: LifecycleJob, token: number, signal: AbortSignal) {
    if (!current(job, token)) return false
    phase.value = 'checking'
    const outcome = await readLifecycleOutcome(api, lifecycle, job, signal)
    if (!current(job, token)) return false
    if (outcome.state === 'not-applied') {
      if (acknowledged) lifecycleConflict()
      phase.value = 'not-applied'
      error.value = null
      return false
    }
    bind(job, outcome.draft, outcome.source)
    return true
  }
  async function perform(job: LifecycleJob, token: number, signal: AbortSignal) {
    if (!current(job, token)) return false
    if (!sameDocument(job.binding.editor.snapshot(), job.document)) lifecycleConflict()
    phase.value = 'writing'
    const body = { expected_draft_revision: job.revision, epoch: job.epoch }
    if (job.action === 'discard') {
      const result = await lifecycle.discard(body, signal)
      if (!current(job, token)) return false
      checkLifecycleDraft(api, job, result)
    } else {
      if (!job.trash) return lifecycleConflict()
      const result = await lifecycle.restore(
        { ...body, snapshot_id: job.trash.snapshot_id },
        signal,
      )
      if (!current(job, token)) return false
      checkLifecycleDraft(api, job, result.draft)
      checkRecovery(job, result.source)
    }
    acknowledged = true
    return checkJob(job, token, signal)
  }
  function start(action: 'discard' | 'restore', confirmed: true, snapshotId?: string) {
    if (confirmed !== true) return Promise.resolve(false)
    if (operation) return Promise.resolve(false)
    if (pending || ['stale', 'disposed'].includes(phase.value)) return Promise.resolve(false)
    return run(async (token, signal) => {
      const binding = options.binding.value,
        access = { ...options.access.value }
      if (!valid(binding)) throw new ApiFailure('client', 'invalid_review_context')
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
      const initialState = binding.sync.state()
      if (
        action === 'restore' &&
        (initialState.dirty || initialState.inFlight || initialState.hasUnconfirmedWrite)
      )
        throw new ApiFailure('client', 'draft_restore_blocked')
      phase.value = 'synchronizing'
      error.value = null
      if (!(await binding.sync.flush())) {
        if (token === lifetime) {
          error.value = binding.sync.state().error
          if (['stale', 'disposed'].includes(binding.sync.state().phase)) stop('stale')
          else phase.value = 'sync-blocked'
        }
        return false
      }
      const state = binding.sync.state()
      const before = binding.editor.snapshot()
      const formal = await optionalVersion(api.formal(signal))
      if (token !== lifetime) return false
      if ((formal?.revision.revision_id ?? null) !== state.baseRevision) lifecycleConflict()
      const baseline = documentFromSeed(api.original, formal ?? undefined)
      const trash = action === 'restore' ? await lifecycle.discarded(signal) : null
      const job: LifecycleJob = Object.freeze({
        action,
        binding,
        document: before,
        baseline,
        revision: state.revision,
        baseRevision: state.baseRevision,
        epoch: access.epoch,
        generation: access.generation,
        trash,
      })
      if (!current(job, token)) return false
      if (
        action === 'restore' &&
        (!sameDocument(before, baseline) || trash?.snapshot_id !== snapshotId)
      ) {
        if (trash?.snapshot_id !== snapshotId) lifecycleConflict()
        throw new ApiFailure('client', 'draft_restore_blocked')
      }
      if (job.revision < 1) throw new ApiFailure('client', 'review_no_changes')
      if (!sameDocument(binding.editor.snapshot(), before)) lifecycleConflict()
      pending = job
      acknowledged = false
      binding.sync.invalidate()
      return perform(job, token, signal)
    })
  }
  function check() {
    if (operation) return operation
    const job = pending
    if (!job || ['stale', 'disposed'].includes(phase.value)) return Promise.resolve(false)
    return run((token, signal) => checkJob(job, token, signal))
  }
  function retry() {
    if (operation) return operation
    const job = pending
    if (!job || phase.value !== 'not-applied') return Promise.resolve(false)
    return run(async (token, signal) => {
      // Repeat the read immediately before an explicitly requested repeat write.
      if (await checkJob(job, token, signal)) return true
      if (!current(job, token) || phase.value !== 'not-applied') return false
      return perform(job, token, signal)
    })
  }
  watch(
    () => [
      options.access.value.generation,
      options.access.value.epoch,
      options.access.value.canWrite,
    ],
    (next, previous) => {
      if ((operation || pending) && next.some((value, index) => value !== previous[index])) {
        error.value = new ApiFailure('client', 'lease_conflict')
        stop('stale')
      }
    },
    { flush: 'sync' },
  )
  watch(
    options.binding,
    (binding) => {
      if (binding !== owned) stop('stale')
    },
    { flush: 'sync' },
  )
  onScopeDispose(() => {
    stop('disposed')
    if (options.disposeBinding !== false) owned.sync.dispose()
  })
  return {
    phase: readonly(phase),
    error: readonly(error),
    busy: readonly(busy),
    source: readonly(source),
    locked,
    discard: (confirmed: true) => start('discard', confirmed),
    restore: (snapshotId: string, confirmed: true) => start('restore', confirmed, snapshotId),
    check,
    retry,
    async prepareLeave() {
      if (operation || pending || ['stale', 'disposed'].includes(phase.value)) return false
      return owned.sync.flush()
    },
  }
}
