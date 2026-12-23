import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { createReviewContextApi, type ReviewSelection } from './reviewContextApi'
import { useReviewLoader } from './useReviewLoader'
import type { RawResult } from './types'

function selection(suffix = 'a'): ReviewSelection {
  return {
    patientId: `patient-${suffix}`,
    taskId: `task-${suffix}`,
    imageId: `image-${suffix}`,
    modelId: 'model',
    rawVersion: `raw-${suffix}`,
  }
}
function payload(selected: ReviewSelection, suffix: string): unknown {
  const box = {
    source: 'model',
    box_id: 'box',
    raw_box_id: 'box',
    category: 'Caries',
    rectangle: { x1: 10, y1: 20, x2: 40, y2: 50 },
    included: true,
    confirmed: false,
  }
  if (suffix === 'task')
    return {
      task_id: selected.taskId,
      patient_id: selected.patientId,
      status: 'succeeded',
      cancel_requested: false,
      created_at: '2026-10-18T00:00:00Z',
      model_ids: ['model'],
      items: [
        {
          ordinal: 0,
          upload_id: 'upload',
          image_id: selected.imageId,
          status: 'succeeded',
          persistence_status: 'saved',
          error_code: '',
          result_refs: {
            models: [
              { model_id: 'model', raw_version: selected.rawVersion, revision_id: 'revision' },
            ],
          },
        },
      ],
    }
  if (suffix === 'raw') {
    const raw: RawResult = {
      task_id: selected.taskId,
      image_id: selected.imageId,
      model_id: 'model',
      raw_version: selected.rawVersion,
      width: 1000,
      height: 500,
      predictions: [
        { raw_box_id: 'box', category: 'Caries', confidence: 0.9, x1: 10, y1: 20, x2: 40, y2: 50 },
      ],
    }
    return raw
  }
  if (suffix === 'formal')
    return {
      boxes: [box],
      revision: {
        revision_id: 'revision',
        parent_revision_id: null,
        raw_version: selected.rawVersion,
        review_status: 'unreviewed',
        all_confirmed: false,
        created_at: '2026-10-18T00:00:00Z',
      },
    }
  if (suffix === 'draft')
    return {
      raw_version: selected.rawVersion,
      draft_revision: 2,
      base_revision_id: 'revision',
      all_confirmed: false,
      updated_at: '2026-10-18T00:00:00Z',
      boxes: [{ ...box, category: 'Impacted' }],
    }
  throw new Error('Unexpected fixture resource')
}
function browser(width = 1000) {
  const revoke = vi.fn(),
    images: { src: string }[] = []
  const NativeURL = URL
  let serial = 0
  vi.stubGlobal(
    'URL',
    class extends NativeURL {
      static createObjectURL = () => `blob:review-${++serial}`
      static revokeObjectURL = revoke
    },
  )
  vi.stubGlobal(
    'Image',
    class {
      src = ''
      decoding = ''
      naturalWidth = width
      naturalHeight = 500
      constructor() {
        images.push(this)
      }
      async decode() {}
    },
  )
  return { revoke, images, urls: () => serial }
}
type Call = { path: string; signal?: AbortSignal }
function component(handle?: (call: Call) => Promise<unknown>) {
  const calls: Call[] = []
  const selected = ref<ReviewSelection | null>(selection())
  const generation = ref(1)
  const api = createReviewContextApi({
    async request<T>(path: string, options: RequestOptions<T>) {
      expect(options.method ?? 'GET').toBe('GET')
      const call = { path, signal: options.signal }
      calls.push(call)
      if (handle) {
        const override = await handle(call)
        if (override !== undefined) return options.decode(override)
      }
      if (path.startsWith('/assets/'))
        return options.decode(new Blob(['fixture'], { type: 'image/png' }))
      const which = path.includes('task-b') ? selection('b') : selection()
      return options.decode(
        payload(which, path.startsWith('/tasks/') ? 'task' : (path.split('/').at(-1) ?? '')),
      )
    },
  })
  let state: ReturnType<typeof useReviewLoader> | null = null
  const wrapper = mount(
    defineComponent({
      setup() {
        state = useReviewLoader(api, selected, generation)
        return () => h('output', state?.context.value?.selection.imageId ?? 'empty')
      },
    }),
  )
  function current() {
    if (!state) throw new Error('Missing mounted loader')
    return state
  }
  return { wrapper, current, selected, generation, calls }
}
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

test('CI09 review loader binds task raw draft formal image and releases owned resource', async () => {
  const resources = browser(),
    page = component()
  try {
    await flushPromises()
    const context = page.current().context.value
    expect(page.wrapper.text()).toBe('image-a')
    expect(context?.selection.patientId).toBe('patient-a')
    expect(context?.original.predictions[0]?.category).toBe('Caries')
    expect(context?.draft?.boxes[0]?.category).toBe('Impacted')
    expect(context?.formal?.revision.revision_id).toBe('revision')
    expect(context?.image.naturalWidth).toBe(1000)
    expect(page.current().loading.value).toBe(false)
    expect(page.current().error.value).toBeNull()
    expect(resources.urls()).toBe(1)
    expect(page.calls.at(-1)?.path).toBe('/assets/image-a')
    page.wrapper.unmount()
    expect(resources.revoke).toHaveBeenCalledExactlyOnceWith('blob:review-1')
    expect(resources.images[0]?.src).toBe('')
  } finally {
    if (page.wrapper.exists()) page.wrapper.unmount()
  }
})

test('CI10 review loader rejects another patient before reading raw or pixels', async () => {
  const resources = browser()
  const page = component(async (call) =>
    call.path.startsWith('/tasks/')
      ? payload({ ...selection(), patientId: 'another-patient' }, 'task')
      : undefined,
  )
  try {
    await flushPromises()
    expect(page.current().context.value).toBeNull()
    expect(page.current().error.value?.code).toBe('invalid_response')
    expect(page.calls.map((call) => call.path)).toEqual(['/tasks/task-a'])
    expect(resources.urls()).toBe(0)
  } finally {
    page.wrapper.unmount()
  }
})

test('CI11 review loader ignores old asset after selection changes and revokes on generation change', async () => {
  const resources = browser()
  let complete: (value: unknown) => void = () => {
    throw new Error('Not initialized')
  }
  const oldAsset = new Promise<unknown>((resolve) => {
    complete = resolve
  })
  const page = component(async (call) => (call.path === '/assets/image-a' ? oldAsset : undefined))
  try {
    await flushPromises()
    const old = page.calls.find((call) => call.path === '/assets/image-a')
    expect(old).toBeDefined()
    page.selected.value = selection('b')
    await flushPromises()
    expect(old?.signal?.aborted).toBe(true)
    expect(page.wrapper.text()).toBe('image-b')
    complete(new Blob(['old fixture'], { type: 'image/png' }))
    await flushPromises()
    expect(page.wrapper.text()).toBe('image-b')
    expect(resources.urls()).toBe(1)
    page.generation.value++
    await flushPromises()
    expect(resources.revoke).toHaveBeenCalledExactlyOnceWith('blob:review-1')
    expect(page.wrapper.text()).toBe('image-b')
    expect(resources.urls()).toBe(2)
  } finally {
    page.wrapper.unmount()
  }
  expect(resources.revoke).toHaveBeenCalledTimes(2)
})

test('CI12 review loader rejects decoded dimensions and revokes invalid image', async () => {
  const resources = browser(1010),
    page = component()
  try {
    await flushPromises()
    expect(page.current().context.value).toBeNull()
    expect(page.current().error.value?.code).toBe('image_dimensions_mismatch')
    expect(page.current().loading.value).toBe(false)
    expect(resources.revoke).toHaveBeenCalledExactlyOnceWith('blob:review-1')
    expect(resources.images[0]?.src).toBe('')
  } finally {
    page.wrapper.unmount()
  }
  expect(resources.revoke).toHaveBeenCalledTimes(1)
})
