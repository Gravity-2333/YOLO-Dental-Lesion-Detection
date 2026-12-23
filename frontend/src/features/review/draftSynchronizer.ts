import { ApiFailure, asApiFailure } from '@/shared/api/errors'
import { contentKey, documentFromSeed } from './reviewDocument'
import type { ReviewApi, DraftState, SyncRequest } from './reviewApi'
import type { ReviewDocument } from './types'
import type { ReviewEditor } from './reviewCommands'

export type SyncAccess = Readonly<{ generation: number; epoch: number | null; canWrite: boolean }>
export type SyncPhase =
  'saved' | 'waiting' | 'saving' | 'uncertain' | 'conflict' | 'failed' | 'stale' | 'disposed'
type Sent = Readonly<{ document: ReviewDocument; request: SyncRequest }>

export function createDraftSynchronizer(options: {
  api: ReviewApi
  editor: ReviewEditor
  initial?: DraftState
  access: () => SyncAccess
  changed?: () => void
}) {
  const { api, editor } = options
  const access = { ...options.access() }
  if (
    !access.canWrite ||
    access.epoch === null ||
    !Number.isSafeInteger(access.epoch) ||
    access.epoch < 1
  )
    throw new ApiFailure('client', 'lease_conflict')
  const epoch = access.epoch
  let saved = documentFromSeed(api.original, options.initial)
  editor.acknowledge(saved)
  let revision = options.initial?.draft_revision ?? 0
  const baseRevision = options.initial?.base_revision_id ?? null
  let phase: SyncPhase = 'saved',
    failure: ApiFailure | null = null
  let first: number | null = null,
    last = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  let controller: AbortController | null = null
  let operation: Promise<boolean> | null = null
  let uncertain: Sent | null = null
  let activeSent: Sent | null = null
  let lifetime = 0
  function emit() {
    options.changed?.()
  }
  function clearTimer() {
    clearTimeout(timer)
    timer = undefined
  }
  function stop(next: 'stale' | 'disposed') {
    if (phase === 'disposed') return
    if (activeSent) uncertain = activeSent
    ++lifetime
    clearTimer()
    controller?.abort()
    controller = null
    operation = null
    activeSent = null
    phase = next
    emit()
  }
  function current() {
    if (phase === 'stale' || phase === 'disposed') return false
    const value = options.access()
    if (!value.canWrite || value.epoch !== epoch || value.generation !== access.generation) {
      stop('stale')
      return false
    }
    return true
  }
  function eligible() {
    return phase === 'saved' || phase === 'waiting' || phase === 'saving'
  }
  function schedule() {
    clearTimer()
    if (!current() || operation || !eligible()) return
    if (!editor.dirty()) {
      first = null
      phase = 'saved'
      emit()
      return
    }
    first ??= Date.now()
    last ||= first
    phase = 'waiting'
    timer = setTimeout(
      () => {
        timer = undefined
        void send()
      },
      Math.max(0, Math.min(last + 800, first + 5000) - Date.now()),
    )
    emit()
  }
  function recordFailure(error: unknown, sent?: Sent) {
    failure = asApiFailure(error)
    if (failure.code === 'lease_conflict' || failure.status === 401 || failure.status === 403) {
      if (sent) uncertain = sent
      stop('stale')
      return
    }
    if (failure.status === 409) phase = 'conflict'
    else if (
      failure.kind === 'network' ||
      failure.kind === 'timeout' ||
      failure.kind === 'protocol' ||
      failure.kind === 'cancelled' ||
      (failure.status !== null && failure.status >= 500)
    ) {
      if (sent) uncertain = sent
      phase = 'uncertain'
    } else phase = 'failed'
    clearTimer()
    emit()
  }
  function checkBase(draft: DraftState) {
    if (draft.base_revision_id !== baseRevision)
      throw new ApiFailure('http', 'revision_conflict', 409)
  }
  function acknowledge(sent: Sent, draft: DraftState) {
    checkBase(draft)
    const server = documentFromSeed(api.original, draft)
    if (
      contentKey(server) !== contentKey(sent.document) ||
      (draft.draft_revision !== sent.request.expected_draft_revision &&
        draft.draft_revision !== sent.request.expected_draft_revision + 1)
    )
      throw new ApiFailure('protocol', 'invalid_response')
    saved = sent.document
    revision = draft.draft_revision
    editor.acknowledge(saved)
    uncertain = null
    failure = null
    phase = editor.dirty() ? 'waiting' : 'saved'
    emit()
  }
  function send(): Promise<boolean> {
    if (operation) return operation
    if (!current() || !eligible()) return Promise.resolve(false)
    if (!editor.dirty()) {
      schedule()
      return Promise.resolve(true)
    }
    clearTimer()
    first = null
    last = 0
    const document = editor.snapshot()
    const sent: Sent = Object.freeze({
      document,
      request: Object.freeze({ ...document, expected_draft_revision: revision, epoch }),
    })
    const token = lifetime
    activeSent = sent
    controller = new AbortController()
    const signal = controller.signal
    phase = 'saving'
    failure = null
    const run = async () => {
      try {
        if (token !== lifetime || !current()) return false
        const draft = await api.sync(sent.request, signal)
        if (token !== lifetime || !current()) return false
        acknowledge(sent, draft)
        return true
      } catch (error) {
        if (token === lifetime && current()) recordFailure(error, sent)
        return false
      } finally {
        if (token === lifetime) {
          controller = null
          operation = null
          activeSent = null
          schedule()
        }
      }
    }
    // Defer entry so even a synchronously throwing transport has a registered operation.
    operation = Promise.resolve().then(run)
    emit()
    return operation
  }
  async function flush(): Promise<boolean> {
    clearTimer()
    if (!current() || !eligible()) return false
    while (operation || editor.dirty()) {
      if (!(await (operation ?? send())) || !current() || !eligible()) return false
      clearTimer()
    }
    schedule()
    return phase === 'saved' && !operation && !editor.dirty()
  }
  async function retry(): Promise<boolean> {
    if (!current() || operation || phase === 'conflict') return false
    if (!uncertain) {
      failure = null
      phase = 'saved'
      return flush()
    }
    const sent = uncertain,
      token = lifetime
    controller = new AbortController()
    const signal = controller.signal
    // Keep writes paused while checking whether the unknown write was accepted.
    const run = async () => {
      try {
        if (token !== lifetime || !current()) return false
        let remote: DraftState | null
        try {
          remote = await api.draft(signal)
        } catch (error) {
          if (
            error instanceof ApiFailure &&
            error.kind === 'http' &&
            error.status === 404 &&
            revision === 0
          )
            remote = null
          else throw error
        }
        if (token !== lifetime || !current()) return false
        if (remote) {
          checkBase(remote)
          const key = contentKey(documentFromSeed(api.original, remote))
          if (
            key === contentKey(sent.document) &&
            (remote.draft_revision === sent.request.expected_draft_revision ||
              remote.draft_revision === sent.request.expected_draft_revision + 1)
          ) {
            acknowledge(sent, remote)
            return true
          }
          if (remote.draft_revision !== revision || key !== contentKey(saved))
            throw new ApiFailure('http', 'revision_conflict', 409)
        }
        uncertain = null
        failure = null
        phase = 'saved'
        return true
      } catch (error) {
        if (token === lifetime && current()) recordFailure(error)
        return false
      } finally {
        if (token === lifetime) {
          operation = null
          controller = null
          emit()
        }
      }
    }
    operation = Promise.resolve().then(run)
    emit()
    if (!(await operation)) return false
    return flush()
  }
  return Object.freeze({
    state: () =>
      Object.freeze({
        phase,
        revision,
        baseRevision,
        rawVersion: api.original.raw_version,
        dirty: editor.dirty(),
        inFlight: operation !== null,
        error: failure,
        hasUnconfirmedWrite: uncertain !== null,
      }),
    notify() {
      if (!current()) return
      first ??= Date.now()
      last = Date.now()
      schedule()
    },
    flush,
    retry,
    invalidate: () => stop('stale'),
    dispose: () => stop('disposed'),
  })
}

export type DraftSynchronizer = ReturnType<typeof createDraftSynchronizer>
