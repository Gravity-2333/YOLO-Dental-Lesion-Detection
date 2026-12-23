import { afterEach, expect, test, vi } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import { createReviewApi, type DraftState, type SyncRequest } from './reviewApi'
import { createReviewEditor } from './reviewCommands'
import { createDraftSynchronizer, type SyncAccess } from './draftSynchronizer'
import type { RawResult } from './types'

const raw: RawResult = {
  task_id: 'task',
  image_id: 'image',
  model_id: 'model',
  raw_version: 'raw',
  width: 1000,
  height: 500,
  predictions: [
    { raw_box_id: 'box', category: 'Caries', confidence: 0.9, x1: 10, y1: 20, x2: 40, y2: 50 },
  ],
}
function draft(body: SyncRequest, revision: number): DraftState {
  return {
    raw_version: body.raw_version,
    boxes: structuredClone([...body.boxes]),
    all_confirmed: body.all_confirmed ?? false,
    draft_revision: revision,
    base_revision_id: null,
    updated_at: '2026-10-18T00:00:00Z',
  }
}
function deferred() {
  let resolve: (value: unknown) => void = () => {
    throw new Error('Not initialized')
  }
  const promise = new Promise<unknown>((done) => {
    resolve = done
  })
  return { promise, resolve }
}
type Call = {
  path: string
  method: string
  body?: unknown
  signal?: AbortSignal
  protection?: string
}
function harness(handle: (call: Call) => Promise<unknown>) {
  const calls: Call[] = []
  const api = createReviewApi(
    {
      async request<T>(path: string, settings: RequestOptions<T>) {
        const call = {
          path,
          method: settings.method ?? 'GET',
          body: settings.body,
          signal: settings.signal,
          protection: settings.protection,
        }
        calls.push(call)
        return settings.decode(await handle(call))
      },
    },
    raw,
  )
  const editor = createReviewEditor(raw)
  let access: SyncAccess = { generation: 1, epoch: 5, canWrite: true }
  const sync = createDraftSynchronizer({ api, editor, access: () => access })
  return {
    calls,
    editor,
    sync,
    setAccess(value: SyncAccess) {
      access = value
    },
  }
}
afterEach(() => vi.useRealTimers())

test('UL31 completed edits debounce max wait and late acknowledgement preserve newer commands', async () => {
  vi.useFakeTimers()
  const first = deferred()
  let writes = 0
  const h = harness(async (call) => {
    if (++writes === 1) return first.promise
    return draft(call.body as SyncRequest, 2)
  })
  try {
    h.editor.setCategory('box', 'Impacted')
    h.sync.notify()
    for (let i = 0; i < 11; i++) {
      await vi.advanceTimersByTimeAsync(400)
      h.editor.setCategory('box', i % 2 ? 'Impacted' : 'Periapical_Lesion')
      h.sync.notify()
    }
    await vi.advanceTimersByTimeAsync(599)
    expect(h.calls).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(1)
    expect(h.calls).toHaveLength(1)
    const sent = h.calls[0]?.body as SyncRequest
    expect(h.calls[0]).toMatchObject({
      path: '/reviews/task/image/model/draft',
      method: 'PUT',
      protection: 'lease',
    })
    expect(sent.epoch).toBe(5)
    expect(sent.expected_draft_revision).toBe(0)
    h.editor.setIncluded('box', false)
    h.sync.notify()
    expect(sent.boxes[0]?.included).toBe(true)
    const history = h.editor.history()
    first.resolve(draft(sent, 1))
    await vi.advanceTimersByTimeAsync(0)
    expect(h.sync.state()).toMatchObject({ revision: 1, dirty: true, phase: 'waiting' })
    expect(h.editor.history()).toEqual(history)
    await vi.advanceTimersByTimeAsync(799)
    expect(h.calls).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(h.calls).toHaveLength(2)
    expect(h.sync.state()).toMatchObject({ revision: 2, dirty: false, phase: 'saved' })
    expect(await h.sync.flush()).toBe(true)
    expect(h.calls).toHaveLength(2)
  } finally {
    h.sync.dispose()
  }
})

test('UL32 uncertain write reconciles exact snapshot before later edit and stops on remote conflict', async () => {
  vi.useFakeTimers()
  let remote: DraftState | null = null,
    writes = 0
  const h = harness(async (call) => {
    if (call.method === 'GET') {
      if (!remote) throw new Error('Remote not initialized')
      return remote
    }
    writes++
    const body = call.body as SyncRequest
    remote = draft(body, body.expected_draft_revision + 1)
    if (writes === 1) throw new ApiFailure('timeout', 'request_timeout')
    if (writes === 3) {
      remote.draft_revision++
      const firstBox = remote.boxes[0]
      if (!firstBox) throw new Error('Missing fixture box')
      remote.boxes[0] = { ...firstBox, category: 'Periapical_Lesion' }
      throw new ApiFailure('network', 'connection_unconfirmed')
    }
    return remote
  })
  try {
    h.editor.setCategory('box', 'Impacted')
    h.sync.notify()
    expect(await h.sync.flush()).toBe(false)
    expect(h.sync.state()).toMatchObject({
      phase: 'uncertain',
      dirty: true,
      hasUnconfirmedWrite: true,
    })
    await vi.advanceTimersByTimeAsync(10000)
    expect(writes).toBe(1)
    h.editor.setCategory('box', 'Caries')
    h.editor.confirmBox('box')
    h.sync.notify()
    expect(await h.sync.retry()).toBe(true)
    expect(h.calls.map((call) => call.method)).toEqual(['PUT', 'GET', 'PUT'])
    expect(h.sync.state()).toMatchObject({ revision: 2, dirty: false, phase: 'saved' })
    h.editor.setIncluded('box', false)
    h.sync.notify()
    expect(await h.sync.flush()).toBe(false)
    const local = h.editor.snapshot()
    expect(await h.sync.retry()).toBe(false)
    expect(h.sync.state()).toMatchObject({ phase: 'conflict', dirty: true, revision: 2 })
    expect(h.editor.snapshot()).toBe(local)
    await vi.advanceTimersByTimeAsync(10000)
    expect(writes).toBe(3)
    expect(await h.sync.retry()).toBe(false)
    expect(writes).toBe(3)
  } finally {
    h.sync.dispose()
  }
})

test('UL33 changed permission invalidates pending response and retains unsynchronized editor', async () => {
  vi.useFakeTimers()
  const response = deferred()
  const h = harness(() => response.promise)
  h.editor.setCategory('box', 'Impacted')
  h.sync.notify()
  const waiting = h.sync.flush()
  await vi.advanceTimersByTimeAsync(0)
  expect(h.calls).toHaveLength(1)
  const sent = h.calls[0]?.body as SyncRequest
  const history = h.editor.history()
  h.setAccess({ generation: 2, epoch: 6, canWrite: true })
  h.sync.notify()
  expect(h.calls[0]?.signal?.aborted).toBe(true)
  expect(h.sync.state()).toMatchObject({ phase: 'stale', dirty: true, hasUnconfirmedWrite: true })
  response.resolve({ ...draft(sent, 1), raw_version: 'another-result' })
  expect(await waiting).toBe(false)
  expect(h.sync.state()).toMatchObject({ phase: 'stale', revision: 0, dirty: true })
  expect(h.editor.history()).toEqual(history)
  expect(await h.sync.flush()).toBe(false)
  expect(await h.sync.retry()).toBe(false)
  await vi.advanceTimersByTimeAsync(10000)
  expect(h.calls).toHaveLength(1)
  h.sync.dispose()
  expect(h.sync.state()).toMatchObject({ phase: 'disposed', dirty: true, inFlight: false })
})
