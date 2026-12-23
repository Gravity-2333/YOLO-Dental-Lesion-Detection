import { computed, effectScope, onScopeDispose, readonly, shallowRef, watch, type Ref } from 'vue'
import { ApiFailure, asApiFailure } from '@/shared/api/errors'
import { contentKey, documentFromSeed } from './reviewDocument'
import { createReviewDraftBinding, useReviewLifecycle } from './useReviewLifecycle'
import { useReviewSubmission } from './useReviewSubmission'
import type { DraftState, ReviewApi } from './reviewApi'
import type { RecoverySource, ReviewLifecycleApi } from './reviewLifecycleApi'
import type { FormalResult } from './reviewCommitChecks'
import type { ReviewEditor } from './reviewCommands'
import type { SyncAccess } from './draftSynchronizer'
import { createDraftSynchronizer } from './draftSynchronizer'

export type ModelChangeDecision = 'submit' | 'discard' | 'cancel'
type Family = 'submit' | 'lifecycle'

/** One editor authority, one operation lock, independently replaceable child scopes. */
export function useReviewSession(options: {
  api: ReviewApi
  lifecycle: ReviewLifecycleApi
  initial?: DraftState
  formal: FormalResult | null
  access: Readonly<Ref<SyncAccess>>
  initialSource?: RecoverySource | null
  editor?: ReviewEditor
}) {
  const tick = shallowRef(0),
    formal = shallowRef(options.formal)
  const error = shallowRef<ApiFailure | null>(null),
    source = shallowRef(options.initialSource ?? null)
  const authority = { ...options.access.value }
  const changed = () => {
    tick.value++
  }
  if (
    options.editor &&
    contentKey(options.editor.snapshot()) !==
      contentKey(documentFromSeed(options.api.original, options.initial))
  )
    throw new ApiFailure('client', 'invalid_review_context')
  const binding = shallowRef(
    options.editor
      ? Object.freeze({
          editor: options.editor,
          sync: createDraftSynchronizer({
            api: options.api,
            editor: options.editor,
            initial: options.initial,
            access: () => options.access.value,
            changed,
          }),
        })
      : createReviewDraftBinding(options.api, options.initial, () => options.access.value, changed),
  )
  if ((options.initial?.base_revision_id ?? null) !== (formal.value?.revision.revision_id ?? null))
    throw new ApiFailure('client', 'invalid_review_context')
  if (
    source.value &&
    (source.value.raw_version !== options.api.original.raw_version ||
      source.value.from_older_version !==
        (source.value.source_base_revision_id !== (options.initial?.base_revision_id ?? null)))
  )
    throw new ApiFailure('client', 'invalid_review_context')
  function children() {
    const scope = effectScope()
    const sync = shallowRef(binding.value.sync)
    const operations = scope.run(() => ({
      submit: useReviewSubmission({
        api: options.api,
        editor: binding.value.editor,
        sync,
        access: options.access,
        formal,
        syncChanged: changed,
        disposeBinding: false,
      }),
      lifecycle: useReviewLifecycle({
        api: options.api,
        lifecycle: options.lifecycle,
        binding,
        access: options.access,
        syncChanged: changed,
        disposeBinding: false,
      }),
    }))
    if (!operations) throw new Error('Review child scope was inactive')
    return { scope, sync, ...operations }
  }
  const controls = shallowRef(children())
  const active = shallowRef<Family | 'leave' | 'retry-draft' | null>(null),
    reserved = shallowRef<Family | null>(null)
  let disposed = false,
    lifetime = 0
  const stale = computed(
    () =>
      !options.access.value.canWrite ||
      options.access.value.epoch !== authority.epoch ||
      options.access.value.generation !== authority.generation,
  )
  const syncState = computed(() => {
    void tick.value
    return binding.value.sync.state()
  })
  const retryableDraft = computed(
    () => syncState.value.phase === 'uncertain' || syncState.value.phase === 'failed',
  )
  const phase = computed(() =>
    reserved.value ? controls.value[reserved.value].phase.value : 'idle',
  )
  const document = computed(() => {
    void tick.value
    return binding.value.editor.snapshot()
  })
  const history = computed(() => {
    void tick.value
    return binding.value.editor.history()
  })
  const hasReviewDraft = computed(
    () =>
      contentKey(document.value) !==
      contentKey(documentFromSeed(options.api.original, formal.value ?? undefined)),
  )
  const locked = computed(
    () =>
      disposed ||
      stale.value ||
      active.value !== null ||
      reserved.value !== null ||
      controls.value.submit.locked.value ||
      controls.value.lifecycle.locked.value,
  )
  const needsUnloadWarning = computed(
    () =>
      active.value !== null ||
      reserved.value !== null ||
      syncState.value.dirty ||
      syncState.value.inFlight ||
      syncState.value.hasUnconfirmedWrite,
  )
  function rebuild(family: Family) {
    const previous = controls.value
    if (family === 'submit') {
      binding.value = Object.freeze({ editor: binding.value.editor, sync: previous.sync.value })
      source.value = null
    } else source.value = previous.lifecycle.source.value
    // Child cleanup cannot invalidate the newly transferred binding.
    previous.scope.stop()
    controls.value = children()
    changed()
  }
  async function run(family: Family, action: () => Promise<boolean>, recovery = false) {
    if (
      disposed ||
      stale.value ||
      active.value !== null ||
      (recovery ? reserved.value !== family || phase.value === 'conflict' : locked.value)
    )
      return false
    const token = lifetime
    reserved.value = family
    active.value = family
    error.value = null
    try {
      const result = await action()
      if (disposed || token !== lifetime) return false
      if (result) {
        rebuild(family)
        reserved.value = null
      } else {
        const child = controls.value[family]
        error.value = child.error.value
        // Failing the draft flush does not leave a commit or a discard/restore to reconcile.
        if (!child.locked.value) reserved.value = null
      }
      changed()
      return result
    } catch (cause) {
      if (!disposed && token === lifetime) error.value = asApiFailure(cause)
      return false
    } finally {
      if (!disposed && token === lifetime) active.value = null
    }
  }
  function submit() {
    if (!locked.value && !hasReviewDraft.value) {
      error.value = new ApiFailure('client', 'review_no_changes')
      return Promise.resolve(false)
    }
    return run('submit', () => controls.value.submit.submit())
  }
  async function synchronizeDraft(action: 'leave' | 'retry-draft') {
    if (disposed || active.value !== null || reserved.value !== null) return false
    const state = syncState.value
    if (action === 'leave' && !state.dirty && !state.inFlight && !state.hasUnconfirmedWrite)
      return true
    if (action === 'retry-draft' && (state.inFlight || !retryableDraft.value)) return false
    if (locked.value) return false
    const token = lifetime
    active.value = action
    try {
      const result =
        action === 'retry-draft'
          ? await binding.value.sync.retry()
          : await controls.value.submit.prepareLeave()
      if (!disposed && token === lifetime) {
        changed()
        error.value = result ? null : binding.value.sync.state().error
        return result
      }
      return false
    } finally {
      if (!disposed && token === lifetime) active.value = null
    }
  }
  watch(
    () => [
      options.access.value.generation,
      options.access.value.epoch,
      options.access.value.canWrite,
    ],
    () => {
      if (stale.value) {
        binding.value.sync.invalidate()
        changed()
      }
    },
    { flush: 'sync' },
  )
  onScopeDispose(() => {
    disposed = true
    lifetime++
    controls.value.scope.stop()
    binding.value.sync.dispose()
  })
  return {
    binding: readonly(binding),
    formal: readonly(formal),
    source: readonly(source),
    error: readonly(error),
    active: readonly(active),
    document,
    history,
    syncState,
    retryableDraft,
    hasReviewDraft,
    locked,
    stale,
    needsUnloadWarning,
    phase,
    recoveryFamily: computed(() =>
      active.value || stale.value || phase.value === 'conflict' ? null : reserved.value,
    ),
    apply(command: (editor: ReviewEditor) => boolean) {
      if (disposed || locked.value) return false
      const applied = command(binding.value.editor)
      if (applied) {
        binding.value.sync.notify()
        changed()
      }
      return applied
    },
    submit,
    retrySubmit: () => run('submit', () => controls.value.submit.retry(), true),
    discard: (confirmed: true) =>
      run('lifecycle', () => controls.value.lifecycle.discard(confirmed)),
    restore: (snapshotId: string, confirmed: true) =>
      run('lifecycle', () => controls.value.lifecycle.restore(snapshotId, confirmed)),
    checkLifecycle: () => run('lifecycle', () => controls.value.lifecycle.check(), true),
    retryLifecycle: () => run('lifecycle', () => controls.value.lifecycle.retry(), true),
    prepareLeave: () => synchronizeDraft('leave'),
    retryDraft: () => synchronizeDraft('retry-draft'),
    async prepareModelChange(decision: ModelChangeDecision) {
      if (decision === 'cancel' || locked.value) return false
      if (!hasReviewDraft.value) return synchronizeDraft('leave')
      return decision === 'submit'
        ? submit()
        : run('lifecycle', () => controls.value.lifecycle.discard(true))
    },
  }
}
export type ReviewSession = ReturnType<typeof useReviewSession>
