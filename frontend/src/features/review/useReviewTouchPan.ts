import { onBeforeUnmount, onMounted, watch, type Ref } from 'vue'
import { panViewport, zoomAt, type Point, type Viewport } from './geometry'

/** Touch browsing never emits a document edit, even on hybrid mouse/touch devices. */
export function useReviewTouchPan(
  host: Ref<HTMLElement | null>,
  viewport: Ref<Viewport>,
  enabled: () => boolean,
  cancelMouse: () => void,
) {
  let target: HTMLElement | null = null
  let active: { ids: number[]; point: Point; distance: number | null } | null = null
  const cancel = () => {
    active = null
  }
  function sample(event: TouchEvent) {
    if (!target || event.touches.length < 1 || event.touches.length > 2) return null
    const touches = Array.from(event.touches).sort((a, b) => a.identifier - b.identifier)
    const first = touches[0]
    if (!first) return null
    const second = touches[1]
    const bounds = target.getBoundingClientRect()
    const point = {
      x: (first.clientX + (second?.clientX ?? first.clientX)) / 2 - bounds.left,
      y: (first.clientY + (second?.clientY ?? first.clientY)) / 2 - bounds.top,
    }
    const distance = second
      ? Math.hypot(first.clientX - second.clientX, first.clientY - second.clientY)
      : null
    if (distance !== null && distance < 1) return null
    return { ids: touches.map((touch) => touch.identifier), point, distance }
  }
  function start(event: TouchEvent) {
    cancel()
    if (!enabled()) return
    const next = sample(event)
    if (!next) return
    cancelMouse()
    active = next
    event.preventDefault()
  }
  function move(event: TouchEvent) {
    if (!enabled()) {
      cancel()
      return
    }
    if (!active) return
    const next = sample(event)
    if (
      !next ||
      next.ids.length !== active.ids.length ||
      next.ids.some((id, i) => id !== active?.ids[i])
    ) {
      cancel()
      return
    }
    const scaled =
      active.distance !== null && next.distance !== null
        ? zoomAt(
            viewport.value,
            Math.max(0.05, Math.min(8, (viewport.value.scale * next.distance) / active.distance)),
            active.point,
          )
        : viewport.value
    viewport.value = panViewport(scaled, {
      x: next.point.x - active.point.x,
      y: next.point.y - active.point.y,
    })
    active = next
    event.preventDefault()
  }
  watch(enabled, cancel, { flush: 'sync' })
  onMounted(() => {
    target = host.value
    target?.addEventListener('touchstart', start, { passive: false })
    target?.addEventListener('touchmove', move, { passive: false })
    target?.addEventListener('touchend', cancel)
    target?.addEventListener('touchcancel', cancel)
    window.addEventListener('blur', cancel)
  })
  onBeforeUnmount(() => {
    cancel()
    target?.removeEventListener('touchstart', start)
    target?.removeEventListener('touchmove', move)
    target?.removeEventListener('touchend', cancel)
    target?.removeEventListener('touchcancel', cancel)
    window.removeEventListener('blur', cancel)
  })
  return { cancel }
}
