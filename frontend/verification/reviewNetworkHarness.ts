import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { effectScope, nextTick, ref, shallowRef } from 'vue'
import { createSessionController } from '@/features/session/sessionController'
import { startSessionLifecycle } from '@/features/session/sessionLifecycle'
import { createReviewContextApi, type ReviewSelection } from '@/features/review/reviewContextApi'
import { createReviewEditor } from '@/features/review/reviewCommands'
import { createDraftSynchronizer, type SyncAccess } from '@/features/review/draftSynchronizer'
import { useReviewSubmission } from '@/features/review/useReviewSubmission'
import { contentKey, documentFromSeed } from '@/features/review/reviewDocument'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { objectValue, invalidResponse } from '@/shared/api/validation'
import { ApiFailure } from '@/shared/api/errors'

const origin = 'http://127.0.0.1:8003'
const sha = (value: unknown) => createHash('sha256').update(JSON.stringify(value)).digest('hex')

export async function run(build: { buildId: string; schemaSha256: string }) {
  const cookies = new Map<string, string>()
  const trace: { path: string; method: string; status: number }[] = []
  let loseNextCommit = false,
    lost = 0
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(
      typeof input === 'string' ? input : input instanceof URL ? input.href : input.url,
      origin,
    )
    if (url.origin !== origin) throw new Error('BI87 denies external requests')
    const headers = new Headers(init?.headers)
    if (cookies.size)
      headers.set('Cookie', [...cookies].map(([key, value]) => `${key}=${value}`).join('; '))
    const method = init?.method ?? 'GET'
    if (method !== 'GET' && method !== 'HEAD') headers.set('Origin', origin)
    const response = await fetch(url, { ...init, headers })
    for (const cookie of response.headers.getSetCookie()) {
      const pair = cookie.split(';')[0]
      if (!pair) continue
      const at = pair.indexOf('=')
      if (at <= 0) continue
      const key = pair.slice(0, at),
        value = pair.slice(at + 1)
      if (!value) cookies.delete(key)
      else cookies.set(key, value)
    }
    trace.push({ path: url.pathname, method, status: response.status })
    if (loseNextCommit && method === 'POST' && url.pathname.endsWith('/commit') && response.ok) {
      loseNextCommit = false
      lost++
      await response.body?.cancel()
      throw new TypeError('Synthetic loss after successful commit response headers')
    }
    return response
  }
  const session = createSessionController({ fetch: fetcher, tabId: 'bi87-network-client', build })
  const access = ref<SyncAccess>({ generation: 0, epoch: null, canWrite: false })
  const unsubscribe = session.subscribe((view) => {
    access.value = {
      generation: view.generation,
      epoch: view.lease?.epoch ?? null,
      canWrite:
        view.phase === 'signed-in' &&
        view.connection === 'ready' &&
        view.compatible === true &&
        view.lease?.writable === true,
    }
  })
  let activeScope: ReturnType<typeof effectScope> | null = null
  let stopLifecycle: (() => void) | null = null
  try {
    await session.initialize()
    await session.login('p2-fixture-password-only')
    if (!session.snapshot().lease?.writable) await session.acquire()
    assert.equal(access.value.canWrite, true)
    class VisibleDocument extends EventTarget {
      visibilityState: DocumentVisibilityState = 'visible'
    }
    stopLifecycle = startSessionLifecycle(session, {
      document: new VisibleDocument(),
      window: new EventTarget(),
      now: () => performance.now(),
    })
    const tasks = await session.api.request('/tasks', {
      query: { page: 1, page_size: 20 },
      decode: (value) => decodeSchema('Page_TaskDetail_', value),
    })
    assert.equal(tasks.total, 1, 'Clone must contain exactly the accepted synthetic EV04 task')
    const task = tasks.items[0],
      item = task?.items.find((value) => value.image_id && value.result_refs?.models?.length)
    const models = item?.result_refs?.models
    const model = models?.find((value) => value.model_id === task?.model_ids?.[0]) ?? models?.[0]
    if (!task || !item?.image_id || !model || !models)
      throw new Error('Synthetic completed model reference missing')
    const selected: ReviewSelection = {
      patientId: task.patient_id,
      taskId: task.task_id,
      imageId: item.image_id,
      modelId: model.model_id,
      rawVersion: model.raw_version,
    }
    const loader = createReviewContextApi(session.api)
    const metadata = await loader.load(selected, new AbortController().signal)
    if (!metadata.draft || !metadata.formal) throw new Error('Saved EV04 baseline required')
    const rawBefore: Record<string, string> = {}
    for (const value of models) {
      const ctx = await loader.load(
        { ...selected, modelId: value.model_id, rawVersion: value.raw_version },
        new AbortController().signal,
      )
      rawBefore[value.model_id] = sha(ctx.original)
    }
    const editor = createReviewEditor(decodeSchema('RawResult', metadata.original), metadata.draft)
    const target = editor.snapshot().boxes[0]
    if (!target) throw new Error('Real-model fixture must have an editable box')
    const sync = shallowRef(
      createDraftSynchronizer({
        api: metadata.api,
        editor,
        initial: metadata.draft,
        access: () => access.value,
      }),
    )
    const formal = shallowRef(metadata.formal)
    activeScope = effectScope()
    const submission = activeScope.run(() =>
      useReviewSubmission({ api: metadata.api, editor, sync, access, formal }),
    )
    if (!submission) throw new Error('Vue submission scope missing')
    editor.setCategory(target.box_id, target.category === 'Impacted' ? 'Caries' : 'Impacted')
    sync.value.notify()
    const history = editor.history(),
      generation = access.value.generation
    loseNextCommit = true
    assert.equal(await submission.submit(), false)
    await nextTick()
    assert.equal(lost, 1)
    assert.equal(
      submission.phase.value,
      'stale',
      'Real session failure must invalidate old submission',
    )
    assert.equal(session.snapshot().connection, 'unconfirmed')
    assert.ok(access.value.generation > generation)
    assert.equal(await submission.retry(), false)
    assert.deepEqual(editor.history(), history)
    activeScope.stop()
    activeScope = null

    // No focus event or explicit initialize: the lifecycle must notice the
    // connection invalidated by a business request and recheck on its own tick.
    const recoveryDeadline = Date.now() + 16_000
    while (!access.value.canWrite && Date.now() < recoveryDeadline)
      await new Promise((resolve) => setTimeout(resolve, 100))
    assert.equal(access.value.canWrite, true)
    const recovered = await loader.load(selected, new AbortController().signal)
    if (!recovered.draft || !recovered.formal)
      throw new Error('Accepted revision missing after reconnect')
    assert.notEqual(recovered.formal.revision.revision_id, metadata.formal.revision.revision_id)
    assert.equal(
      contentKey(documentFromSeed(recovered.api.original, recovered.formal)),
      contentKey(editor.snapshot()),
    )
    assert.equal(
      contentKey(documentFromSeed(recovered.api.original, recovered.draft)),
      contentKey(editor.snapshot()),
    )
    assert.deepEqual(editor.history(), history)
    const firstRevision = recovered.formal.revision.revision_id
    const nextSync = shallowRef(
      createDraftSynchronizer({
        api: recovered.api,
        editor,
        initial: recovered.draft,
        access: () => access.value,
      }),
    )
    const nextFormal = shallowRef(recovered.formal)
    activeScope = effectScope()
    const nextSubmission = activeScope.run(() =>
      useReviewSubmission({
        api: recovered.api,
        editor,
        sync: nextSync,
        access,
        formal: nextFormal,
      }),
    )
    if (!nextSubmission) throw new Error('Recovered Vue scope missing')

    const beforeStale = await recovered.api.draft()
    const beforeConflictGeneration = access.value.generation
    await assert.rejects(
      recovered.api.sync({
        ...editor.snapshot(),
        epoch: access.value.epoch ?? 0,
        expected_draft_revision: beforeStale.draft_revision - 1,
      }),
      (error) =>
        error instanceof ApiFailure && error.status === 409 && error.code === 'revision_conflict',
    )
    assert.equal(
      access.value.generation,
      beforeConflictGeneration,
      'Ordinary CAS conflict must stay local',
    )
    assert.deepEqual(await recovered.api.draft(), beforeStale)

    const current = editor.snapshot().boxes.find((value) => value.box_id === target.box_id)
    if (!current) throw new Error('Recovered box missing')
    editor.setIncluded(current.box_id, !current.included)
    nextSync.value.notify()
    assert.equal(await nextSubmission.submit(), true)
    assert.notEqual(nextFormal.value.revision.revision_id, firstRevision)
    assert.equal(await nextSubmission.prepareLeave(), true)
    assert.equal(editor.history().undo, history.undo + 1)
    const revisions = await session.api.request(
      `/reviews/${selected.taskId}/${selected.imageId}/${selected.modelId}/revisions`,
      {
        query: { page: 1, page_size: 20 },
        decode(value) {
          const page = objectValue(value)
          if (!Array.isArray(page.items)) return invalidResponse()
          return page.items.map((item) => decodeSchema('ReviewRevision', item))
        },
      },
    )
    assert.ok(revisions.some((value) => value.revision_id === firstRevision))
    assert.ok(
      revisions.some((value) => value.revision_id === nextFormal.value.revision.revision_id),
    )
    const rawAfter: Record<string, string> = {}
    for (const value of models) {
      const ctx = await loader.load(
        { ...selected, modelId: value.model_id, rawVersion: value.raw_version },
        new AbortController().signal,
      )
      rawAfter[value.model_id] = sha(ctx.original)
    }
    assert.deepEqual(rawAfter, rawBefore)
    const afterTasks = await session.api.request('/tasks', {
      query: { page: 1, page_size: 20 },
      decode: (value) => decodeSchema('Page_TaskDetail_', value),
    })
    assert.equal(afterTasks.total, 1)
    const result = {
      scenario: 'BI87',
      passed: true,
      selection: selected,
      rawBefore,
      rawAfter,
      firstRevision,
      finalRevision: nextFormal.value.revision.revision_id,
      history: editor.history(),
      generationBeforeLoss: generation,
      generationAfterRecovery: access.value.generation,
      lostCommitResponses: lost,
      postCommitCount: trace.filter(
        (value) => value.method === 'POST' && value.path.endsWith('/commit'),
      ).length,
      staleDraftConflicts: trace.filter((value) => value.status === 409).length,
      noNewDetectionTasks: true,
      transport: 'real loopback HTTP, in-memory cookie adapter; one injected response loss',
      recovery: 'automatic visible lifecycle tick; no manual initialize/focus after loss',
      ui: 'Vue effectScope without DOM; not browser/page/device acceptance',
      trace,
    }
    activeScope.stop()
    activeScope = null
    stopLifecycle()
    stopLifecycle = null
    await session.logout()
    return result
  } finally {
    activeScope?.stop()
    stopLifecycle?.()
    unsubscribe()
    session.dispose()
    cookies.clear()
  }
}
