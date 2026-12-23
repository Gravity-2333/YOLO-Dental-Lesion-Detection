import { defineComponent, h, ref, type PropType } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, expect, test } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import { createReviewApi, type DraftState, type SyncRequest } from './reviewApi'
import { createReviewLifecycleApi, type RecoverySource } from './reviewLifecycleApi'
import { useReviewSession, type ModelChangeDecision, type ReviewSession } from './useReviewSession'
import { useReviewNavigation } from './useReviewNavigation'
import type { DiscardedDraft } from './reviewLifecycleChecks'
import type { FormalResult } from './reviewCommitChecks'
import type { RawResult } from './types'

const cleanups: (() => void)[] = []
afterEach(() => cleanups.splice(0).forEach((cleanup) => cleanup()))
const Harness = defineComponent({
  props: { start: { type: Function as PropType<() => void>, required: true } },
  setup(props) {
    props.start()
    return () => h('span', 'review')
  },
})
function fixture(mode: 'commit-wait' | 'sync-wait' | 'unknown-discard') {
  const raw: RawResult = {
    task_id: 'task',
    image_id: 'image',
    model_id: 'model-a',
    raw_version: 'raw',
    width: 64,
    height: 64,
    predictions: [
      { raw_box_id: 'box', category: 'Caries', confidence: 0.9, x1: 1, y1: 2, x2: 20, y2: 30 },
    ],
  }
  let formal: FormalResult = {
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
    draft_revision: 1,
    all_confirmed: false,
    boxes: structuredClone(formal.boxes),
    updated_at: '2026-10-18T08:00:00Z',
  }
  let trash: DiscardedDraft | null = null,
    source: RecoverySource | null = null
  let waited = false,
    commitCount = 0,
    lost = false
  let complete: () => void = () => {
    throw new Error('No wait')
  }
  const gate = new Promise<void>((resolve) => {
    complete = resolve
  })
  const calls: { path: string; method: string; body: unknown }[] = []
  const access = ref({ generation: 1, epoch: 7, canWrite: true })
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      const method = options.method ?? 'GET'
      calls.push({ path, method, body: structuredClone(options.body) })
      let value: unknown
      if (method === 'PUT') {
        if (mode === 'unknown-discard' && !waited) {
          waited = true
          throw new ApiFailure('network', 'connection_unconfirmed')
        }
        if (mode === 'sync-wait' && !waited) {
          waited = true
          await gate
        }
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
        const body = options.body as {
          epoch: number
          expected_draft_revision: number
          snapshot_id?: string
        }
        expect(body.expected_draft_revision).toBe(remote.draft_revision)
        if (path.endsWith('/commit')) {
          if (mode === 'commit-wait' && !waited) {
            waited = true
            await gate
          }
          formal = {
            revision: {
              ...formal.revision,
              revision_id: `revision-${++commitCount}`,
              parent_revision_id: formal.revision.revision_id,
              review_status: 'modified',
              all_confirmed: remote.all_confirmed ?? false,
            },
            boxes: structuredClone(remote.boxes),
          }
          remote = { ...remote, base_revision_id: formal.revision.revision_id }
          source = null
          value = formal
        } else if (path.endsWith('/discard')) {
          trash = { snapshot_id: 'trash', draft: structuredClone(remote) }
          remote = {
            ...remote,
            draft_revision: remote.draft_revision + 1,
            boxes: structuredClone(formal.boxes),
            all_confirmed: formal.revision.all_confirmed,
          }
          source = null
          value = remote
          if (mode === 'unknown-discard' && !lost) {
            lost = true
            throw new ApiFailure('timeout', 'response_timeout')
          }
        } else {
          if (!trash || body.snapshot_id !== trash.snapshot_id) throw new Error('Missing trash')
          source = {
            raw_version: 'raw',
            snapshot_id: trash.snapshot_id,
            source_draft_revision: trash.draft.draft_revision,
            source_base_revision_id: trash.draft.base_revision_id,
            from_older_version: trash.draft.base_revision_id !== remote.base_revision_id,
            restored_at: '2026-10-18T08:00:01Z',
          }
          remote = {
            ...remote,
            draft_revision: remote.draft_revision + 1,
            boxes: structuredClone(trash.draft.boxes),
            all_confirmed: trash.draft.all_confirmed,
          }
          trash = null
          value = { draft: remote, source }
        }
      } else if (path.endsWith('/formal')) value = formal
      else if (path.endsWith('/discarded')) {
        if (!trash) throw new ApiFailure('http', 'resource_not_found', 404)
        value = trash
      } else if (path.endsWith('/recovery-source')) {
        if (!source) throw new ApiFailure('http', 'resource_not_found', 404)
        value = source
      } else value = remote
      return options.decode(structuredClone(value))
    },
  }
  let handle: ReviewSession | undefined
  const api = createReviewApi(client, raw),
    lifecycle = createReviewLifecycleApi(client, raw)
  return {
    calls,
    complete,
    access,
    remote: () => remote,
    formal: () => formal,
    setup() {
      handle = useReviewSession({
        api,
        lifecycle,
        initial: structuredClone(remote),
        formal: structuredClone(formal),
        access,
      })
      return handle
    },
    control() {
      if (!handle) throw new Error('Not mounted')
      return handle
    },
  }
}
function mounted(mode: Parameters<typeof fixture>[0]) {
  const f = fixture(mode)
  const wrapper = mount(Harness, { props: { start: f.setup } })
  cleanups.push(() => {
    if (wrapper.exists()) wrapper.unmount()
  })
  return f
}

test('CI23 session serializes operations and transfers sync safely across child scopes', async () => {
  const f = mounted('commit-wait'),
    session = f.control()
  expect(await session.retrySubmit()).toBe(false)
  expect(session.apply((editor) => editor.setCategory('box', 'Impacted'))).toBe(true)
  const editor = session.binding.value.editor,
    committing = session.submit()
  await flushPromises()
  expect(session.locked.value).toBe(true)
  expect(session.apply((current) => current.setIncluded('box', false))).toBe(false)
  expect(await session.discard(true)).toBe(false)
  expect(await session.restore('trash', true)).toBe(false)
  f.complete()
  expect(await committing).toBe(true)
  expect(session.binding.value.editor).toBe(editor)
  expect(session.history.value.undo).toBe(1)
  expect(session.binding.value.sync.state().phase).toBe('saved')
  expect(session.apply((current) => current.setCategory('box', 'Periapical_Lesion'))).toBe(true)
  expect(await session.prepareLeave()).toBe(true)
  expect(await session.discard(true)).toBe(true)
  expect(session.document.value.boxes[0]?.category).toBe('Impacted')
  expect(session.binding.value.sync.state().phase).toBe('saved')
  expect(await session.restore('trash', true)).toBe(true)
  expect(session.document.value.boxes[0]?.category).toBe('Periapical_Lesion')
  expect(session.source.value?.snapshot_id).toBe('trash')
  expect(session.apply((current) => current.confirmAll())).toBe(true)
  expect(await session.submit()).toBe(true)
  expect(session.source.value).toBeNull()
  expect(session.binding.value.sync.state().phase).toBe('saved')
  expect(f.calls.filter((c) => c.path.endsWith('/commit') && c.method === 'POST')).toHaveLength(2)
})

test('CI24 router leave flushes only draft while model change requires a decision', async () => {
  const f = fixture('sync-wait')
  let decision: ModelChangeDecision = 'cancel',
    choices = 0
  const reviewProps = {
    start() {
      const session = f.setup()
      useReviewNavigation(session, async () => {
        choices++
        return decision
      })
    },
  }
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/review', component: Harness, props: reviewProps },
      {
        path: '/other',
        component: Object.assign(() => h('span', 'other'), { displayName: 'OtherFixture' }),
      },
    ],
  })
  const first = '/review?patient=p&task=task&image=image&model=model-a'
  await router.push(first)
  const wrapper = mount(() => h(RouterView), {
    global: { plugins: [router] },
  })
  cleanups.push(() => {
    if (wrapper.exists()) wrapper.unmount()
  })
  await router.isReady()
  expect(f.control().apply((editor) => editor.setCategory('box', 'Impacted'))).toBe(true)
  const leaving = router.push('/other')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/review')
  const warning = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(warning)
  expect(warning.defaultPrevented).toBe(true)
  expect(f.control().apply((editor) => editor.confirmAll())).toBe(false)
  f.complete()
  await leaving
  expect(router.currentRoute.value.path).toBe('/other')
  const afterLeave = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(afterLeave)
  expect(afterLeave.defaultPrevented).toBe(false)
  expect(f.calls.filter((c) => c.method === 'POST')).toHaveLength(0)
  await router.push(first)
  expect(f.control().hasReviewDraft.value).toBe(true)
  const second = first.replace('model-a', 'model-b')
  await router.push(second)
  expect(router.currentRoute.value.query.model).toBe('model-a')
  expect(choices).toBe(1)
  decision = 'submit'
  await router.push(second)
  expect(router.currentRoute.value.query.model).toBe('model-b')
  expect(choices).toBe(2)
  expect(f.calls.filter((c) => c.path.endsWith('/commit') && c.method === 'POST')).toHaveLength(1)
})

test('CI25 unknown lifecycle keeps the session locked until read back transfers ownership', async () => {
  const f = mounted('unknown-discard'),
    session = f.control()
  session.apply((editor) => editor.setCategory('box', 'Impacted'))
  const before = session.binding.value.editor
  expect(await session.discard(true)).toBe(false)
  expect(session.retryableDraft.value).toBe(true)
  expect(session.recoveryFamily.value).toBeNull()
  expect(await session.checkLifecycle()).toBe(false)
  expect(await session.retrySubmit()).toBe(false)
  expect(await session.retryDraft()).toBe(true)
  expect(session.recoveryFamily.value).toBeNull()
  expect(f.calls.every((call) => call.method !== 'POST')).toBe(true)
  expect(await session.discard(true)).toBe(false)
  expect(session.recoveryFamily.value).toBe('lifecycle')
  expect(session.locked.value).toBe(true)
  expect(session.needsUnloadWarning.value).toBe(true)
  expect(await session.submit()).toBe(false)
  expect(await session.prepareLeave()).toBe(false)
  expect(session.binding.value.editor).toBe(before)
  expect(await session.checkLifecycle()).toBe(true)
  expect(session.binding.value.editor).not.toBe(before)
  expect(session.binding.value.sync.state().phase).toBe('saved')
  expect(session.locked.value).toBe(false)
  expect(session.apply((editor) => editor.setCategory('box', 'Periapical_Lesion'))).toBe(true)
  expect(await session.prepareLeave()).toBe(true)
  expect(f.remote().boxes[0]?.category).toBe('Periapical_Lesion')
  expect(f.calls.filter((c) => c.path.endsWith('/discard') && c.method === 'POST')).toHaveLength(1)
})
