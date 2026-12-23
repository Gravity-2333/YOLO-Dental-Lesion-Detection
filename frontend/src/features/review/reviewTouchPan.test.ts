import { defineComponent, h, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import { useReviewTouchPan } from './useReviewTouchPan'

test('CI50 touch browsing pans only in pan mode and cancels interrupted gestures', () => {
  const enabled = ref(false)
  const viewport = ref({ scale: 4, offsetX: 10, offsetY: 20 })
  const cancelMouse = vi.fn()
  const wrapper = mount(
    defineComponent({
      setup() {
        const host = ref<HTMLElement | null>(null)
        useReviewTouchPan(host, viewport, () => enabled.value, cancelMouse)
        return () => h('div', { ref: host })
      },
    }),
  )
  const element = wrapper.element
  function touch(type: string, points: { identifier: number; clientX: number; clientY: number }[]) {
    const event = new Event(type, { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'touches', { value: points })
    element.dispatchEvent(event)
    return event.defaultPrevented
  }
  const point = (x: number, y: number, identifier = 1) => ({ identifier, clientX: x, clientY: y })
  try {
    expect(touch('touchstart', [point(100, 100)])).toBe(false)
    touch('touchmove', [point(120, 130)])
    expect(viewport.value).toEqual({ scale: 4, offsetX: 10, offsetY: 20 })
    enabled.value = true
    expect(touch('touchstart', [point(100, 100)])).toBe(true)
    expect(touch('touchmove', [point(120, 130)])).toBe(true)
    expect(viewport.value).toEqual({ scale: 4, offsetX: 30, offsetY: 50 })
    touch('touchstart', [point(120, 130), point(150, 150, 2)])
    touch('touchmove', [point(160, 160)])
    expect(viewport.value.offsetX).toBe(30)
    touch('touchend', [])
    touch('touchstart', [point(160, 160)])
    touch('touchcancel', [])
    touch('touchmove', [point(200, 200)])
    expect(viewport.value.offsetX).toBe(30)
    touch('touchstart', [point(200, 200)])
    enabled.value = false
    enabled.value = true
    expect(touch('touchmove', [point(250, 250)])).toBe(false)
    touch('touchstart', [point(250, 250)])
    window.dispatchEvent(new Event('blur'))
    touch('touchmove', [point(300, 300)])
    expect(viewport.value).toEqual({ scale: 4, offsetX: 30, offsetY: 50 })
    expect(cancelMouse).toHaveBeenCalledTimes(5)
    vi.spyOn(element, 'getBoundingClientRect').mockReturnValue(new DOMRect(100, 50, 400, 300))
    touch('touchstart', [point(200, 150), point(300, 150, 2)])
    // Reordered touches still preserve identity and the image beneath their midpoint.
    expect(touch('touchmove', [point(400, 170, 2), point(200, 170)])).toBe(true)
    expect(viewport.value).toEqual({ scale: 8, offsetX: -40, offsetY: 20 })
    touch('touchmove', [point(100, 170), point(500, 170, 2)])
    expect(viewport.value.scale).toBe(8)
    touch('touchend', [point(100, 170)])
    const stopped = { ...viewport.value }
    touch('touchmove', [point(150, 170)])
    expect(viewport.value).toEqual(stopped)
    viewport.value = { scale: 4, offsetX: 30, offsetY: 50 }
  } finally {
    wrapper.unmount()
  }
  expect(touch('touchstart', [point(0, 0)])).toBe(false)
  touch('touchmove', [point(10, 10)])
  expect(viewport.value).toEqual({ scale: 4, offsetX: 30, offsetY: 50 })
})
