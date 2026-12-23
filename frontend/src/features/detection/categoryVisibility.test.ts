import { flushPromises, mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import { createApiClient } from '@/shared/api/client'
import { createDetectionApi, type TaskItem, type TaskModel } from './detectionApi'
import DetectionViewer from './DetectionViewer.vue'

test('CI49 category visibility retries an empty selection and rejects a late preview after image changes', async () => {
  const revoke = vi.fn()
  const NativeURL = URL
  let serial = 0
  vi.stubGlobal(
    'URL',
    class extends NativeURL {
      static createObjectURL = () => `blob:visibility-${++serial}`
      static revokeObjectURL = revoke
    },
  )
  const model: TaskModel = {
    model_id: 'model',
    raw_version: 'raw-one',
    annotated_asset_id: 'annotated-one',
    model_input_asset_id: 'input-one',
  }
  const item: TaskItem = {
    ordinal: 0,
    upload_id: 'upload',
    image_id: 'image-one',
    status: 'succeeded',
    persistence_status: 'saved',
    error_code: '',
    result_refs: { models: [model] },
  }
  const raw = {
    task_id: 'task',
    image_id: 'image-one',
    model_id: 'model',
    raw_version: 'raw-one',
    width: 64,
    height: 64,
    predictions: [
      { raw_box_id: 'one', category: 'Caries', confidence: 0.9, x1: 1, y1: 2, x2: 20, y2: 30 },
      { raw_box_id: 'two', category: 'Impacted', confidence: 0.8, x1: 30, y1: 30, x2: 50, y2: 60 },
    ],
  }
  const previews: string[] = []
  let fail = true
  let resolveLate: ((value: Response) => void) | undefined
  const fetcher: typeof fetch = async (input, init) => {
    expect(init?.method ?? 'GET').toBe('GET')
    const target = new URL(String(input), 'http://127.0.0.1')
    if (target.pathname.endsWith('/raw'))
      return Response.json(
        target.pathname.includes('image-two')
          ? { ...raw, image_id: 'image-two', raw_version: 'raw-two' }
          : raw,
      )
    if (target.pathname.endsWith('/visualization')) {
      previews.push(target.search)
      if (fail && target.searchParams.get('categories') === '') {
        fail = false
        return Response.json(
          { code: 'capability_unavailable', message: 'unused', request_id: 'visibility-fixture' },
          { status: 503 },
        )
      }
      if (previews.length === 4)
        return new Promise<Response>((resolve) => {
          resolveLate = resolve
        })
    }
    return new Response(new Blob(['synthetic'], { type: 'image/png' }), {
      headers: { 'Content-Type': 'image/png' },
    })
  }
  const api = createDetectionApi(
    createApiClient({
      access: () => ({ generation: 0, csrfToken: null, tabId: '', leaseEpoch: null }),
      fetch: fetcher,
    }),
  )
  const wrapper = mount(DetectionViewer, {
    props: { api, taskId: 'task', item, model },
    global: { stubs: { HoverImage: { props: ['src'], template: '<img :src="src" />' } } },
  })
  try {
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === '检测结果图')
      ?.trigger('click')
    await flushPromises()
    const checkboxes = wrapper.findAll('input[type="checkbox"]')
    expect(checkboxes).toHaveLength(2)
    await checkboxes[0]?.setValue(false)
    await flushPromises()
    await checkboxes[1]?.setValue(false)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('此功能尚未就绪')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(previews[1]).toBe('?raw_version=raw-one&categories=')
    expect(previews[2]).toBe(previews[1])
    const filteredUrl = wrapper.get('img').attributes('src')
    await wrapper.setProps({ item: { ...item }, model: { ...model } })
    await flushPromises()
    expect(wrapper.get('img').attributes('src')).toBe(filteredUrl)
    expect(
      wrapper.findAll('input').every((input) => !(input.element as HTMLInputElement).checked),
    ).toBe(true)
    expect(previews).toHaveLength(3)
    await checkboxes[0]?.setValue(true)
    await flushPromises()
    expect(resolveLate).toBeDefined()
    await wrapper.setProps({
      item: { ...item, image_id: 'image-two' },
      model: { ...model, raw_version: 'raw-two', annotated_asset_id: 'annotated-two' },
    })
    await flushPromises()
    const currentUrl = wrapper.get('img').attributes('src')
    resolveLate?.(
      new Response(new Blob(['late'], { type: 'image/png' }), {
        headers: { 'Content-Type': 'image/png' },
      }),
    )
    await flushPromises()
    expect(wrapper.get('img').attributes('src')).toBe(currentUrl)
    expect(
      wrapper.findAll('input').every((input) => (input.element as HTMLInputElement).checked),
    ).toBe(true)
    expect(revoke).toHaveBeenCalledWith(filteredUrl)
    expect(raw.predictions).toHaveLength(2)
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  }
})
