import { defineComponent, h, onScopeDispose, ref, shallowRef } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import { createReviewApi, type DraftState, type SyncRequest } from './reviewApi'
import { createReviewEditor } from './reviewCommands'
import { createDraftSynchronizer, type SyncAccess } from './draftSynchronizer'
import { useReviewSubmission } from './useReviewSubmission'
import type { FormalResult } from './reviewCommitChecks'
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
type Mode = 'normal' | 'accepted-unknown' | 'not-accepted-unknown' | 'deferred'
function component(mode: Mode, wrongContext = false) {
  let remote: FormalResult = {
    revision: {
      revision_id: 'old',
      parent_revision_id: null,
      raw_version: 'raw',
      review_status: 'unreviewed',
      all_confirmed: false,
      created_at: '2026-10-18T00:00:00Z',
    },
    boxes: [
      {
        source: 'model',
        box_id: 'box',
        raw_box_id: 'box',
        category: 'Caries',
        rectangle: { x1: 10, y1: 20, x2: 40, y2: 50 },
        included: true,
        confirmed: false,
      },
    ],
  }
  let draft: DraftState = {
    raw_version: 'raw',
    base_revision_id: 'old',
    draft_revision: 2,
    boxes: structuredClone(remote.boxes),
    all_confirmed: false,
    updated_at: '2026-10-18T00:00:00Z',
  }
  const initial = structuredClone(draft)
  const calls: { method: string; path: string; body?: unknown; signal?: AbortSignal }[] = []
  let posts = 0,
    complete: (value: unknown) => void = () => {
      throw new Error('No pending response')
    }
  const pending = new Promise<unknown>((resolve) => {
    complete = resolve
  })
  function accept() {
    remote = {
      revision: {
        revision_id: 'review-1',
        parent_revision_id: 'old',
        raw_version: 'raw',
        review_status: 'modified',
        all_confirmed: false,
        created_at: '2026-10-18T00:00:01Z',
      },
      boxes: structuredClone(draft.boxes),
    }
    draft.base_revision_id = 'review-1'
    return structuredClone(remote)
  }
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      const method = options.method ?? 'GET'
      calls.push({ path, method, body: options.body, signal: options.signal })
      let result: unknown
      if (method === 'PUT') {
        const body = options.body as SyncRequest
        expect(body.expected_draft_revision).toBe(draft.draft_revision)
        draft = {
          ...draft,
          boxes: structuredClone([...body.boxes]),
          all_confirmed: body.all_confirmed ?? false,
          draft_revision: draft.draft_revision + 1,
        }
        result = structuredClone(draft)
      } else if (method === 'POST') {
        expect(options.protection).toBe('lease')
        posts++
        if (mode === 'deferred') result = await pending
        else if (mode === 'not-accepted-unknown' && posts === 1)
          throw new ApiFailure('timeout', 'response_timeout')
        else {
          result = accept()
          if (mode === 'accepted-unknown' && posts === 1)
            throw new ApiFailure('network', 'connection_unconfirmed')
        }
      } else result = structuredClone(path.endsWith('/formal') ? remote : draft)
      return options.decode(result)
    },
  }
  const api = createReviewApi(client, raw)
  const submissionApi = wrongContext
    ? createReviewApi(client, { ...raw, raw_version: 'another-raw' })
    : api
  const editor = createReviewEditor(raw, initial)
  const access = ref<SyncAccess>({ generation: 1, epoch: 5, canWrite: true })
  const sync = shallowRef(
    createDraftSynchronizer({ api, editor, initial, access: () => access.value }),
  )
  const formal = shallowRef<FormalResult | null>(structuredClone(remote))
  let service: ReturnType<typeof useReviewSubmission> | null = null
  let initializationError: unknown = null
  const wrapper = mount(
    defineComponent({
      setup() {
        onScopeDispose(() => sync.value.dispose())
        try {
          service = useReviewSubmission({ api: submissionApi, editor, sync, access, formal })
        } catch (cause) {
          initializationError = cause
        }
        return () => h('output', service?.phase.value)
      },
    }),
  )
  function current() {
    if (!service) throw new Error('Missing submission scope')
    return service
  }
  if (!initializationError) {
    editor.setCategory('box', 'Impacted')
    sync.value.notify()
  }
  return {
    wrapper,
    current,
    access,
    sync,
    editor,
    formal,
    calls,
    complete() {
      complete(accept())
    },
    posts: () => posts,
    initializationError: () => initializationError,
  }
}
afterEach(() => vi.useRealTimers())

test('CI13 review submit waits for draft and rebinds committed baseline without clearing undo', async () => {
  vi.useFakeTimers()
  const page = component('normal')
  try {
    const history = page.editor.history()
    expect(await page.current().submit()).toBe(true)
    expect(page.current().phase.value).toBe('saved')
    expect(page.current().locked.value).toBe(false)
    expect(page.calls.map((call) => call.method)).toEqual(['PUT', 'POST', 'GET'])
    expect(page.calls[1]?.body).toEqual({ expected_draft_revision: 3, epoch: 5 })
    expect(page.formal.value?.revision.revision_id).toBe('review-1')
    expect(page.sync.value.state()).toMatchObject({
      baseRevision: 'review-1',
      revision: 3,
      dirty: false,
    })
    expect(page.editor.history()).toEqual(history)
    expect(page.editor.undo()).toBe(true)
    page.sync.value.notify()
    expect(await page.sync.value.flush()).toBe(true)
    expect(page.sync.value.state()).toMatchObject({ revision: 4, baseRevision: 'review-1' })
    expect(page.editor.snapshot().boxes[0]?.category).toBe('Caries')
    expect(page.formal.value?.boxes[0]?.category).toBe('Impacted')
    expect(await page.current().prepareLeave()).toBe(true)
    expect(page.posts()).toBe(1)
  } finally {
    page.wrapper.unmount()
  }
})

test('CI17 review submission rejects mismatched api editor binding before any write', async () => {
  vi.useFakeTimers()
  const page = component('normal', true)
  try {
    expect(page.initializationError()).toBeInstanceOf(ApiFailure)
    expect(page.initializationError()).toMatchObject({
      kind: 'client',
      code: 'invalid_review_context',
    })
    await vi.advanceTimersByTimeAsync(10000)
    expect(page.calls).toHaveLength(0)
    expect(page.editor.dirty()).toBe(false)
  } finally {
    page.wrapper.unmount()
  }
})

test('CI14 unknown accepted review commit is read back without duplicate post', async () => {
  vi.useFakeTimers()
  const page = component('accepted-unknown')
  try {
    expect(await page.current().submit()).toBe(false)
    expect(page.current().phase.value).toBe('uncertain')
    expect(page.current().locked.value).toBe(true)
    expect(await page.current().prepareLeave()).toBe(false)
    await vi.advanceTimersByTimeAsync(10000)
    expect(page.posts()).toBe(1)
    expect(await page.current().retry()).toBe(true)
    expect(page.posts()).toBe(1)
    expect(page.calls.map((call) => call.method)).toEqual(['PUT', 'POST', 'GET', 'GET'])
    expect(page.current().phase.value).toBe('saved')
    expect(page.sync.value.state()).toMatchObject({
      baseRevision: 'review-1',
      revision: 3,
      dirty: false,
    })
  } finally {
    page.wrapper.unmount()
  }
})

test('CI15 changed lease ignores late review commit and preserves local editing history', async () => {
  vi.useFakeTimers()
  const page = component('deferred')
  try {
    const waiting = page.current().submit()
    await flushPromises()
    expect(page.posts()).toBe(1)
    const history = page.editor.history()
    page.access.value = { generation: 2, epoch: 6, canWrite: true }
    await flushPromises()
    expect(page.current().phase.value).toBe('stale')
    expect(page.calls.find((call) => call.method === 'POST')?.signal?.aborted).toBe(true)
    page.complete()
    expect(await waiting).toBe(false)
    expect(page.formal.value?.revision.revision_id).toBe('old')
    expect(page.editor.snapshot().boxes[0]?.category).toBe('Impacted')
    expect(page.editor.history()).toEqual(history)
    expect(await page.current().retry()).toBe(false)
    expect(await page.current().submit()).toBe(false)
    expect(await page.current().prepareLeave()).toBe(false)
    expect(page.posts()).toBe(1)
  } finally {
    page.wrapper.unmount()
  }
})

test('CI16 unknown unaccepted review commit retries exact body after checking saved draft', async () => {
  vi.useFakeTimers()
  const page = component('not-accepted-unknown')
  try {
    expect(await page.current().submit()).toBe(false)
    expect(page.formal.value?.revision.revision_id).toBe('old')
    expect(await page.current().retry()).toBe(true)
    const posts = page.calls.filter((call) => call.method === 'POST')
    expect(posts).toHaveLength(2)
    expect(posts[0]?.body).toEqual(posts[1]?.body)
    expect(page.calls.map((call) => call.method)).toEqual([
      'PUT',
      'POST',
      'GET',
      'GET',
      'POST',
      'GET',
    ])
    expect(page.current().phase.value).toBe('saved')
    expect(page.formal.value?.revision.revision_id).toBe('review-1')
    expect(page.sync.value.state()).toMatchObject({ revision: 3, baseRevision: 'review-1' })
  } finally {
    page.wrapper.unmount()
  }
})
