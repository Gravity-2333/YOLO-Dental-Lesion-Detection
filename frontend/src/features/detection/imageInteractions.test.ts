import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import { createDetectionApi, type TaskItem, type TaskModel } from './detectionApi'
import HoverImage from './HoverImage.vue'
import DetectionViewer from './DetectionViewer.vue'
import * as magnifierCanvas from './magnifierCanvas'

function pixels() {
  vi.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(true)
  vi.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(640)
  vi.spyOn(HTMLImageElement.prototype, 'naturalHeight', 'get').mockReturnValue(480)
}
function animation() {
  const frames: FrameRequestCallback[] = []
  const cancel = vi.fn(() => {
    frames.length = 0
  })
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    frames.push(callback)
    return frames.length
  })
  vi.stubGlobal('cancelAnimationFrame', cancel)
  return {
    frames,
    cancel,
    async draw() {
      const callback = frames.shift()
      if (!callback) throw new Error('Missing pending frame')
      callback(0)
      await flushPromises()
    },
  }
}
function frame(wrapper: VueWrapper) {
  vi.spyOn(wrapper.get('img').element, 'getBoundingClientRect').mockReturnValue(
    new DOMRect(0, 0, 320, 240),
  )
}
async function pointer(wrapper: VueWrapper, pointerType: string, x: number, y: number) {
  wrapper
    .get('img')
    .element.dispatchEvent(
      new PointerEvent('pointermove', { pointerType, clientX: x, clientY: y, bubbles: true }),
    )
  await flushPromises()
}
function comparisonBackend() {
  const paths: string[] = []
  const revoke = vi.fn()
  const NativeURL = URL
  let serial = 0
  vi.stubGlobal(
    'URL',
    class extends NativeURL {
      static createObjectURL = () => `blob:comparison-${++serial}`
      static revokeObjectURL = revoke
    },
  )
  const api = createDetectionApi({
    request: async <T>(path: string, options: RequestOptions<T>) => {
      paths.push(path)
      return options.decode(new Blob(['synthetic image'], { type: 'image/png' }))
    },
  })
  return { api, paths, revoke }
}
const first: TaskModel = {
  model_id: 'model-a',
  raw_version: 'raw-a',
  annotated_asset_id: 'annotation-a',
  model_input_asset_id: 'input-a',
}
const second: TaskModel = {
  model_id: 'model-b',
  raw_version: 'raw-b',
  annotated_asset_id: 'annotation-b',
  model_input_asset_id: 'input-b',
}
function item(models: TaskModel[]): TaskItem {
  return {
    ordinal: 0,
    upload_id: 'upload-one',
    image_id: 'original-one',
    status: 'succeeded',
    persistence_status: 'not_requested',
    result_refs: { models, case_id: null },
    error_code: '',
  }
}
function button(wrapper: VueWrapper, label: string) {
  const result = wrapper.findAll('button').find((value) => value.text() === label)
  if (!result) throw new Error(`Missing button ${label}`)
  return result
}
async function decoded(wrapper: VueWrapper) {
  for (const image of wrapper.findAll('img')) await image.trigger('load')
  await flushPromises()
}

test('CI05 hover lens samples edge pixels adjusts zoom and clears pending work', async () => {
  pixels()
  vi.stubGlobal('innerWidth', 320)
  vi.stubGlobal('innerHeight', 240)
  const frames = animation()
  // The real drawing adapter is checked in the browser; this checks sampling and lifecycle.
  const painter = vi.spyOn(magnifierCanvas, 'paintMagnifier').mockReturnValue(true)
  const wrapper = mount(HoverImage, {
    props: {
      src: 'blob:lens-fixture',
      alt: 'Synthetic lens image',
      enabled: true,
      scale: 1,
      magnification: 2.5,
    },
  })
  try {
    frame(wrapper)
    await pointer(wrapper, 'mouse', 319, 239)
    await frames.draw()
    const lens = document.querySelector<HTMLElement>('.hover-lens')
    expect(lens?.style.display).not.toBe('none')
    expect(lens?.style.left).toBe('88px')
    expect(lens?.style.top).toBe('88px')
    expect(painter.mock.calls[0]?.[2]).toMatchObject({
      sourceX: 464,
      sourceY: 368,
      sourceWidth: 176,
      sourceHeight: 112,
      drawWidth: 220,
      drawHeight: 140,
    })
    const wheel = new WheelEvent('wheel', {
      clientX: 319,
      clientY: 239,
      ctrlKey: true,
      deltaY: -1,
      cancelable: true,
    })
    wrapper.get('img').element.dispatchEvent(wheel)
    expect(wheel.defaultPrevented).toBe(true)
    expect(wrapper.emitted('magnification')?.[0]).toEqual([2.75])
    await wrapper.setProps({ magnification: 2.75 })
    await frames.draw()
    expect(lens?.textContent).toContain('2.75x')
    window.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(lens?.style.display).toBe('none')
    await pointer(wrapper, 'mouse', 120, 100)
    expect(frames.frames).toHaveLength(1)
    wrapper.unmount()
    expect(frames.cancel).toHaveBeenCalled()
    expect(document.querySelector('.hover-lens')).toBeNull()
  } finally {
    if (wrapper.exists()) wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

test('CI06 dual model slider preserves model order clip position and resource cleanup', async () => {
  pixels()
  const backend = comparisonBackend()
  const loadImage = backend.api.image
  let failRight = true
  const reads = vi.spyOn(backend.api, 'image').mockImplementation((id, signal) => {
    if (id === 'annotation-a' && failRight) {
      failRight = false
      return Promise.reject(new ApiFailure('http', 'capability_unavailable', 503))
    }
    return loadImage(id, signal)
  })
  const wrapper = mount(DetectionViewer, {
    props: {
      api: backend.api,
      item: item([first, second]),
      model: first,
      modelOrder: ['model-b', 'model-a'],
    },
  })
  try {
    await flushPromises()
    await button(wrapper, '滑动对比').trigger('click')
    await flushPromises()
    await decoded(wrapper)
    const leftUrl = wrapper.get('img').attributes('src')
    expect(wrapper.get('img').isVisible()).toBe(true)
    expect(wrapper.find('input[type="range"]').exists()).toBe(false)
    await button(wrapper, '重新读取右图').trigger('click')
    await flushPromises()
    await decoded(wrapper)
    expect(reads.mock.calls.map(([id]) => id)).toEqual([
      'original-one',
      'annotation-b',
      'annotation-a',
      'annotation-a',
    ])
    expect(wrapper.get('img').attributes('src')).toBe(leftUrl)
    expect(backend.paths.slice(-2)).toEqual(['/assets/annotation-b', '/assets/annotation-a'])
    expect(wrapper.get('.comparison-labels').text()).toContain('model-b 原始标注')
    const slider = wrapper.get<HTMLInputElement>('input[type="range"]')
    expect(slider.element.value).toBe('50')
    await slider.setValue('72')
    expect(wrapper.get('.after-image').attributes('style')).toContain('inset(0 0 0 72%)')
    expect(wrapper.get('.comparison-divider').attributes('style')).toContain('72%')
    expect(wrapper.text()).toContain('72%')
    await wrapper.get('.after-image').trigger('error')
    expect(wrapper.get('img').attributes('src')).toBe(leftUrl)
    await button(wrapper, '重新读取右图').trigger('click')
    await flushPromises()
    await decoded(wrapper)
    expect(wrapper.get<HTMLInputElement>('input[type="range"]').element.value).toBe('72')
    for (const [label, value] of [
      ['只看左图', '100'],
      ['只看右图', '0'],
      ['对半显示', '50'],
    ] as const) {
      await button(wrapper, label).trigger('click')
      expect(wrapper.get<HTMLInputElement>('input[type="range"]').element.value).toBe(value)
    }
    wrapper.unmount()
    expect(backend.revoke).toHaveBeenCalledTimes(4)
  } finally {
    if (wrapper.exists()) wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

test('CI07 single model slider compares normalized original with its annotation', async () => {
  pixels()
  const backend = comparisonBackend()
  const wrapper = mount(DetectionViewer, {
    props: { api: backend.api, item: item([first]), model: first },
  })
  try {
    await flushPromises()
    await button(wrapper, '滑动对比').trigger('click')
    await flushPromises()
    Object.defineProperty(wrapper.get('.after-image').element, 'naturalWidth', {
      configurable: true,
      value: 320,
    })
    await decoded(wrapper)
    expect(
      wrapper.findAll('.comparison-separate figure').every((figure) => figure.isVisible()),
    ).toBe(true)
    expect(wrapper.get('.comparison-separate').text()).toContain('320 × 480')
    expect(wrapper.find('input[type="range"]').exists()).toBe(false)
    await button(wrapper, '重新读取对比影像').trigger('click')
    await flushPromises()
    await decoded(wrapper)
    expect(backend.paths.slice(-2)).toEqual(['/assets/original-one', '/assets/annotation-a'])
    expect(wrapper.get('.comparison-labels').text()).toContain('规范原图')
    expect(wrapper.get('input[type="range"]').attributes('aria-label')).toContain(
      '规范原图 与 model-a 原始标注',
    )
    expect(wrapper.get('.comparison-stage').isVisible()).toBe(true)
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

test('CI08 touch motion does not start the hover lens', async () => {
  pixels()
  const frames = animation()
  const context = vi.spyOn(HTMLCanvasElement.prototype, 'getContext')
  const wrapper = mount(HoverImage, {
    props: {
      src: 'blob:touch-fixture',
      alt: 'Synthetic touch image',
      enabled: true,
      scale: 1,
      magnification: 2.5,
    },
  })
  try {
    frame(wrapper)
    await pointer(wrapper, 'touch', 120, 100)
    expect(frames.frames).toHaveLength(0)
    expect(context).not.toHaveBeenCalled()
    expect(document.querySelector<HTMLElement>('.hover-lens')?.style.display).toBe('none')
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})
