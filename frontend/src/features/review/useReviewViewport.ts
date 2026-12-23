import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import { fitViewport, toImage, zoomAt, type Point, type Viewport } from './geometry'
import type { ImageSize } from './types'

export type ReviewZoom = Readonly<{ center: Point; scale: number }>
export type ReviewReadingPosition = Readonly<{ selected: string | null; zoom: ReviewZoom | null }>

export function useReviewViewport(
  host: Ref<HTMLElement | null>,
  image: () => ImageSize,
  initialZoom?: ReviewZoom | null,
) {
  const size = ref({ width: 1, height: 1 })
  const viewport = ref<Viewport>({ scale: 1, offsetX: 0, offsetY: 0 })
  const finePointer = ref(false)
  let observer: ResizeObserver | undefined
  let media: MediaQueryList | undefined
  let fittedViewport: Viewport = viewport.value
  let pendingZoom = initialZoom
  const center = () => ({ x: size.value.width / 2, y: size.value.height / 2 })
  function readingZoom(): ReviewZoom | null {
    if (pendingZoom) return pendingZoom
    return viewport.value === fittedViewport
      ? null
      : { center: toImage(center(), viewport.value), scale: viewport.value.scale }
  }
  function fit() {
    viewport.value = fitViewport(image(), size.value)
    fittedViewport = viewport.value
  }
  function zoom(scale: number) {
    viewport.value = zoomAt(viewport.value, Math.max(0.05, Math.min(8, scale)), center())
  }
  function inputChanged() {
    finePointer.value = media?.matches ?? false
  }
  onMounted(() => {
    media = window.matchMedia('(hover: hover) and (pointer: fine)')
    inputChanged()
    media.addEventListener('change', inputChanged)
    observer = new ResizeObserver(([entry]) => {
      if (!entry || entry.contentRect.width <= 0 || entry.contentRect.height <= 0) return
      // Pan, zoom and lesion focus each replace the viewport with a user-selected view.
      const previous = readingZoom()
      pendingZoom = null
      size.value = { width: entry.contentRect.width, height: entry.contentRect.height }
      if (!previous) fit()
      else
        viewport.value = {
          scale: previous.scale,
          offsetX: center().x - previous.center.x * previous.scale,
          offsetY: center().y - previous.center.y * previous.scale,
        }
    })
    if (host.value) observer.observe(host.value)
  })
  watch(() => [image().width, image().height], fit)
  onBeforeUnmount(() => {
    observer?.disconnect()
    media?.removeEventListener('change', inputChanged)
  })
  return {
    size,
    viewport,
    finePointer,
    fit,
    zoom,
    readingZoom,
    scale: computed(() => viewport.value.scale),
  }
}
