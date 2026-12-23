import { computed, nextTick, reactive, ref, useTemplateRef, type Ref } from 'vue'

export type HistoryReadMode = 'replace' | 'refresh' | 'browse'

export function useHistoryPages(trashed: Ref<boolean>) {
  const positions = reactive({ active: 1, trash: 1 })
  const list = computed(() => (trashed.value ? 'trash' : 'active'))
  const page = computed(() => positions[list.value])
  const total = ref<number | null>(null)
  const pages = computed(() => Math.max(1, Math.ceil((total.value ?? 0) / 20)))
  const requestedPage = ref(1)
  const resultStart = useTemplateRef<HTMLElement>('resultStart')
  const retryButton = useTemplateRef<HTMLButtonElement>('retryButton')

  function resetPages() {
    positions.active = positions.trash = 1
  }

  function acceptPage(result: { page: number; total: number }) {
    positions[list.value] = requestedPage.value = result.page
    total.value = result.total
  }

  async function revealPage(origin: Element | null, isCurrent: () => boolean) {
    await nextTick()
    if (
      !isCurrent() ||
      (document.activeElement !== document.body && document.activeElement !== origin)
    )
      return
    const retry = retryButton.value
    const start = retry?.closest('[role="alert"]') ?? resultStart.value
    const target = retry ?? resultStart.value
    target?.focus({ preventScroll: true })
    start?.scrollIntoView?.({ block: 'start' })
  }

  return {
    page,
    pages,
    total,
    requestedPage,
    resetPages,
    acceptPage,
    revealPage,
  }
}
