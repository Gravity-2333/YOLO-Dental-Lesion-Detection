import { watch, type Ref, type WatchSource } from 'vue'

/** Move only the nested task list or image queue, leaving the reader's viewport in place. */
export function useVisibleSelection(
  container: Readonly<Ref<HTMLElement | null>>,
  ...changes: WatchSource[]
) {
  function reveal() {
    const list = container.value
    const selected = list?.querySelector('button[aria-pressed="true"]')
    if (!list || !selected) return
    const bounds = list.getBoundingClientRect()
    const row = selected.getBoundingClientRect()
    const left = bounds.left + list.clientLeft
    const top = bounds.top + list.clientTop
    if (row.left < left || row.width > list.clientWidth) list.scrollLeft += row.left - left
    else if (row.right > left + list.clientWidth)
      list.scrollLeft += row.right - left - list.clientWidth
    if (row.top < top || row.height > list.clientHeight) list.scrollTop += row.top - top
    else if (row.bottom > top + list.clientHeight)
      list.scrollTop += row.bottom - top - list.clientHeight
  }
  watch(changes, reveal, { flush: 'post' })
  watch(
    container,
    (list, _, onCleanup) => {
      if (!list) return
      reveal()
      if (typeof ResizeObserver === 'undefined') return
      const observer = new ResizeObserver(reveal)
      observer.observe(list)
      onCleanup(() => observer.disconnect())
    },
    { flush: 'post' },
  )
  return reveal
}
