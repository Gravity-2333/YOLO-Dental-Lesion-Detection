import { defineComponent, h, ref, shallowRef } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import { createReviewApi, type DraftState, type SyncRequest } from './reviewApi'
import { createReviewLifecycleApi, type RecoverySource } from './reviewLifecycleApi'
import { createReviewDraftBinding, useReviewLifecycle } from './useReviewLifecycle'
import type { DiscardedDraft } from './reviewLifecycleChecks'
import type { FormalResult } from './reviewCommitChecks'
import type { SyncAccess } from './draftSynchronizer'
import type { RawResult } from './types'

const raw: RawResult = {
  task_id: 'task',
  image_id: 'image',
  model_id: 'model',
  raw_version: 'raw',
  width: 64,
  height: 64,
  predictions: [
    { raw_box_id: 'box', category: 'Caries', confidence: 0.9, x1: 1, y1: 2, x2: 20, y2: 30 },
  ],
}
type Mode =
  'normal' | 'unknown-discard' | 'unknown-restore' | 'unaccepted-restore' | 'deferred-restore'
const cleanups: (() => void)[] = []
afterEach(() => {
  cleanups.splice(0).forEach((cleanup) => cleanup())
})

function fixture(mode: Mode) {
  const formal: FormalResult = {
    revision: {
      revision_id: 'base',
      parent_revision_id: null,
      raw_version: 'raw',
      review_status: 'unreviewed',
      all_confirmed: false,
      created_at: '2026-10-18T08:00:00Z',
    },
    boxes: [
      {
        box_id: 'box',
        raw_box_id: 'box',
        source: 'model',
        category: 'Caries',
        rectangle: { x1: 1, y1: 2, x2: 20, y2: 30 },
        included: true,
        confirmed: false,
      },
    ],
  }
  let remote: DraftState = {
    raw_version: 'raw',
    base_revision_id: 'base',
    draft_revision: 2,
    all_confirmed: false,
    boxes: structuredClone(formal.boxes),
    updated_at: '2026-10-18T08:00:00Z',
  }
  let trash: DiscardedDraft | null = mode.includes('restore')
    ? {
        snapshot_id: 'old-snapshot',
        draft: {
          ...structuredClone(remote),
          base_revision_id: 'old-base',
          draft_revision: 1,
          boxes: remote.boxes.map((box) => ({ ...box, category: 'Impacted' })),
        },
      }
    : null
  let origin: RecoverySource | null = null,
    posts = 0
  const calls: { path: string; method: string; body: unknown; signal?: AbortSignal }[] = []
  let complete: () => void = () => {
    throw new Error('No deferred operation')
  }
  const deferred = new Promise<void>((resolve) => {
    complete = resolve
  })
  const access = ref<SyncAccess>({ generation: 1, epoch: 7, canWrite: true })
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      const method = options.method ?? 'GET'
      calls.push({ path, method, body: structuredClone(options.body), signal: options.signal })
      let value: unknown
      if (method === 'PUT') {
        const body = options.body as SyncRequest
        expect(body.expected_draft_revision).toBe(remote.draft_revision)
        remote = {
          ...remote,
          draft_revision: remote.draft_revision + 1,
          boxes: structuredClone([...body.boxes]),
          all_confirmed: body.all_confirmed ?? false,
        }
        value = remote
      } else if (method === 'POST') {
        posts++
        expect(options.protection).toBe('lease')
        const body = options.body as {
          expected_draft_revision: number
          epoch: number
          snapshot_id?: string
        }
        expect(body.epoch).toBe(7)
        expect(body.expected_draft_revision).toBe(remote.draft_revision)
        if (mode === 'deferred-restore') await deferred
        if (mode === 'unaccepted-restore' && posts === 1)
          throw new ApiFailure('timeout', 'response_timeout')
        if (path.endsWith('/discard')) {
          trash = { snapshot_id: 'discarded-snapshot', draft: structuredClone(remote) }
          remote = {
            ...remote,
            boxes: structuredClone(formal.boxes),
            all_confirmed: false,
            draft_revision: remote.draft_revision + 1,
          }
          origin = null
          value = remote
        } else {
          if (!trash || trash.snapshot_id !== body.snapshot_id) throw new Error('Wrong snapshot')
          origin = {
            raw_version: 'raw',
            snapshot_id: trash.snapshot_id,
            source_draft_revision: trash.draft.draft_revision,
            source_base_revision_id: trash.draft.base_revision_id,
            restored_at: '2026-10-18T08:00:01Z',
            from_older_version: trash.draft.base_revision_id !== 'base',
          }
          remote = {
            ...remote,
            boxes: structuredClone(trash.draft.boxes),
            all_confirmed: trash.draft.all_confirmed,
            draft_revision: remote.draft_revision + 1,
          }
          trash = null
          value = { draft: remote, source: origin }
        }
        if ((mode === 'unknown-discard' || mode === 'unknown-restore') && posts === 1)
          throw new ApiFailure('timeout', 'response_timeout')
      } else if (path.endsWith('/formal')) value = formal
      else if (path.endsWith('/discarded')) {
        if (!trash) throw new ApiFailure('http', 'resource_not_found', 404)
        value = trash
      } else if (path.endsWith('/recovery-source')) {
        if (!origin) throw new ApiFailure('http', 'resource_not_found', 404)
        value = origin
      } else value = remote
      return options.decode(structuredClone(value))
    },
  }
  const api = createReviewApi(client, raw),
    lifecycle = createReviewLifecycleApi(client, raw)
  const binding = shallowRef(
    createReviewDraftBinding(api, structuredClone(remote), () => access.value),
  )
  const initial = binding.value
  let handle: ReturnType<typeof useReviewLifecycle> | undefined
  const wrapper = mount(
    defineComponent({
      setup() {
        handle = useReviewLifecycle({ api, lifecycle, binding, access })
        return () => h('span', handle?.phase.value)
      },
    }),
  )
  cleanups.push(() => {
    if (wrapper.exists()) wrapper.unmount()
  })
  return {
    binding,
    initial,
    access,
    calls,
    complete,
    wrapper,
    formal,
    control() {
      if (!handle) throw new Error('Missing lifecycle')
      return handle
    },
    trash: () => trash,
    remote: () => remote,
  }
}

test('CI18 discard flushes draft and restore starts a new editor without changing formal', async () => {
  const f = fixture('normal')
  f.initial.editor.setCategory('box', 'Impacted')
  f.initial.sync.notify()
  expect(await f.control().discard(true)).toBe(true)
  expect(f.calls.filter((c) => c.method !== 'GET').map((c) => c.method)).toEqual(['PUT', 'POST'])
  expect(f.binding.value).not.toBe(f.initial)
  expect(f.binding.value.editor.snapshot().boxes[0]?.category).toBe('Caries')
  expect(f.binding.value.editor.history()).toEqual({ undo: 0, redo: 0 })
  const reset = f.binding.value,
    snapshot = f.trash()
  if (!snapshot) throw new Error('Missing recycled draft')
  expect(await f.control().restore(snapshot.snapshot_id, true)).toBe(true)
  expect(f.binding.value).not.toBe(reset)
  expect(f.binding.value.editor.snapshot().boxes[0]?.category).toBe('Impacted')
  expect(f.binding.value.editor.history()).toEqual({ undo: 0, redo: 0 })
  expect(f.control().source.value?.from_older_version).toBe(false)
  expect(f.binding.value.sync.state().baseRevision).toBe('base')
  expect(f.formal.boxes[0]?.category).toBe('Caries')
  expect(await f.control().prepareLeave()).toBe(true)
})

test('CI19 unknown accepted discard keeps editor until explicit read back without another post', async () => {
  const f = fixture('unknown-discard')
  f.initial.editor.setCategory('box', 'Impacted')
  expect(await f.control().discard(true)).toBe(false)
  expect(f.control().phase.value).toBe('uncertain')
  expect(f.binding.value).toBe(f.initial)
  expect(f.initial.editor.snapshot().boxes[0]?.category).toBe('Impacted')
  expect(await f.control().prepareLeave()).toBe(false)
  expect(await f.control().check()).toBe(true)
  expect(f.calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  expect(f.binding.value.editor.snapshot().boxes[0]?.category).toBe('Caries')
})

test('CI20 unknown accepted restore verifies persisted source before replacing editor', async () => {
  const f = fixture('unknown-restore')
  expect(await f.control().restore('old-snapshot', true)).toBe(false)
  expect(f.binding.value).toBe(f.initial)
  expect(f.control().source.value).toBeNull()
  expect(await f.control().check()).toBe(true)
  expect(f.calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  expect(f.binding.value.editor.snapshot().boxes[0]?.category).toBe('Impacted')
  expect(f.control().source.value?.from_older_version).toBe(true)
  expect(f.control().source.value?.source_base_revision_id).toBe('old-base')
  expect(f.binding.value.sync.state().baseRevision).toBe('base')
})

test('CI21 unaccepted restore requires read back and explicit repeat with the same CAS', async () => {
  const f = fixture('unaccepted-restore')
  expect(await f.control().restore('old-snapshot', true)).toBe(false)
  expect(await f.control().retry()).toBe(false)
  expect(f.calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  expect(await f.control().check()).toBe(false)
  expect(f.control().phase.value).toBe('not-applied')
  expect(f.binding.value).toBe(f.initial)
  expect(await f.control().retry()).toBe(true)
  const posts = f.calls.filter((c) => c.method === 'POST')
  expect(posts).toHaveLength(2)
  expect(posts[1]?.body).toEqual(posts[0]?.body)
  expect(f.binding.value.editor.snapshot().boxes[0]?.category).toBe('Impacted')
})

test('CI22 generation change fences delayed restore and unmount cleans the old binding', async () => {
  const f = fixture('deferred-restore')
  const pending = f.control().restore('old-snapshot', true)
  await flushPromises()
  const write = f.calls.find((c) => c.method === 'POST')
  expect(write).toBeDefined()
  f.access.value = { generation: 2, epoch: 8, canWrite: true }
  expect(f.control().phase.value).toBe('stale')
  expect(write?.signal?.aborted).toBe(true)
  f.complete()
  expect(await pending).toBe(false)
  expect(f.binding.value).toBe(f.initial)
  expect(f.initial.editor.snapshot().boxes[0]?.category).toBe('Caries')
  expect(f.control().source.value).toBeNull()
  expect(await f.control().check()).toBe(false)
  expect(f.calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  f.wrapper.unmount()
  expect(f.initial.sync.state().phase).toBe('disposed')
})
