import { defineComponent, h, ref, shallowRef } from 'vue'
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { createReviewApi, type DraftState, type SyncRequest } from './reviewApi'
import { createReviewDraftBinding } from './useReviewLifecycle'
import { useReviewSubmission } from './useReviewSubmission'
import type { FormalResult } from './reviewCommitChecks'
import type { RawResult } from './types'

test('CI26 first unchanged persisted draft does not post and single confirmation remains valid', async () => {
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
  let remote: DraftState = {
    raw_version: 'raw',
    base_revision_id: null,
    draft_revision: 1,
    all_confirmed: false,
    updated_at: '2026-10-18T08:00:00Z',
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
  const calls: string[] = []
  const api = createReviewApi(
    {
      async request<T>(_path: string, options: RequestOptions<T>) {
        const method = options.method ?? 'GET'
        calls.push(method)
        let result: unknown
        if (method === 'PUT') {
          const body = options.body as SyncRequest
          expect(body.expected_draft_revision).toBe(remote.draft_revision)
          remote = {
            ...remote,
            draft_revision: remote.draft_revision + 1,
            boxes: structuredClone([...body.boxes]),
            all_confirmed: body.all_confirmed ?? false,
          }
          result = remote
        } else if (method === 'POST') {
          expect(remote.boxes[0]?.confirmed).toBe(true)
          expect(options.body).toEqual({ expected_draft_revision: 2, epoch: 7 })
          const formal: FormalResult = {
            revision: {
              revision_id: 'confirmed-box',
              parent_revision_id: null,
              raw_version: 'raw',
              review_status: 'unreviewed',
              all_confirmed: false,
              created_at: '2026-10-18T08:00:01Z',
            },
            boxes: structuredClone(remote.boxes),
          }
          remote = { ...remote, base_revision_id: formal.revision.revision_id }
          result = formal
        } else result = remote
        return options.decode(structuredClone(result))
      },
    },
    raw,
  )
  const access = ref({ generation: 1, epoch: 7, canWrite: true })
  const binding = createReviewDraftBinding(api, structuredClone(remote), () => access.value)
  const sync = shallowRef(binding.sync),
    formal = shallowRef<FormalResult | null>(null)
  let service: ReturnType<typeof useReviewSubmission> | null = null
  const wrapper = mount(
    defineComponent({
      setup() {
        service = useReviewSubmission({ api, editor: binding.editor, sync, access, formal })
        return () => h('span', service?.phase.value)
      },
    }),
  )
  function current() {
    if (!service) throw new Error('Not mounted')
    return service
  }
  try {
    expect(await current().submit()).toBe(false)
    expect(current().error.value?.code).toBe('review_no_changes')
    expect(current().locked.value).toBe(false)
    expect(sync.value.state().phase).toBe('saved')
    expect(calls).toHaveLength(0)
    expect(formal.value).toBeNull()
    binding.editor.confirmBox('box')
    sync.value.notify()
    expect(await current().submit()).toBe(true)
    expect(calls).toEqual(['PUT', 'POST', 'GET'])
    expect(formal.value?.revision.review_status).toBe('unreviewed')
    expect(formal.value?.revision.all_confirmed).toBe(false)
    expect(sync.value.state().baseRevision).toBe('confirmed-box')
    expect(binding.editor.history().undo).toBe(1)
  } finally {
    wrapper.unmount()
  }
})
