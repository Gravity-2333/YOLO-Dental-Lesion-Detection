import {
  computed,
  nextTick,
  onScopeDispose,
  ref,
  shallowRef,
  useId,
  useTemplateRef,
  watch,
} from 'vue'
import {
  asApiFailure,
  canKeepReadSnapshot,
  readFailureMessage,
  type ApiFailure,
} from '@/shared/api/errors'
import { readAvailablePage } from '@/shared/api/pagination'
import { createRequestScope } from '@/shared/api/requestScope'
import type { ConversationSummary, LegacyConversationSummary } from './conversationsApi'

type Summary = ConversationSummary | LegacyConversationSummary
type Page<S> = { items: S[]; total: number; page: number; page_size: number }

export function conversationKey(item: Summary) {
  return 'record_key' in item ? item.record_key : item.conversation_id
}

function matchesSnapshot(item: Summary, snapshot: Summary) {
  if ('record_key' in item || 'record_key' in snapshot)
    return conversationKey(item) === conversationKey(snapshot)
  return (
    item.patient_id === snapshot.patient_id &&
    item.revision === snapshot.revision &&
    item.stale === snapshot.stale &&
    item.lifecycle_revision === snapshot.lifecycle_revision &&
    item.lifecycle_state === snapshot.lifecycle_state &&
    item.updated_at === snapshot.updated_at
  )
}

export function useConversationBrowser<S extends Summary, D extends S>(options: {
  list: (page: number, signal: AbortSignal) => Promise<Page<S>>
  read: (item: S, signal: AbortSignal) => Promise<D>
  generation: () => number
  filters: () => unknown[]
  available: () => boolean
  locked: () => boolean
  ownLocked: () => boolean
}) {
  const opened = ref(false),
    page = ref(1),
    total = ref<number | null>(null)
  const items = shallowRef<S[]>([]),
    selected = shallowRef<S | null>(null),
    detail = shallowRef<D | null>(null)
  const loading = ref(false),
    detailLoading = ref(false),
    error = ref('')
  const detailFailure = shallowRef<ApiFailure | null>(null)
  const detailError = computed(() =>
    detailFailure.value ? readFailureMessage(detailFailure.value) : '',
  )
  const detailUnavailable = computed(
    () => detailFailure.value?.status === 403 || detailFailure.value?.status === 404,
  )
  const listScope = createRequestScope(),
    detailScope = createRequestScope()
  const detailId = useId(),
    detailAnchor = useTemplateRef<HTMLElement>('detailAnchor'),
    listHeading = useTemplateRef<HTMLElement>('listHeading')
  const selectedKey = computed(() => (selected.value ? conversationKey(selected.value) : ''))
  let resumeKey = '',
    refreshAfterUnlock = false

  function clearDetail() {
    detailScope.dispose()
    selected.value = null
    detail.value = null
    detailLoading.value = false
    detailFailure.value = null
  }
  function clearList() {
    listScope.dispose()
    items.value = []
    total.value = null
    loading.value = false
    error.value = ''
  }
  async function readDetail(item: S) {
    const ticket = detailScope.begin()
    selected.value = item
    detailLoading.value = true
    detailFailure.value = null
    try {
      detail.value = ticket.accept(await options.read(item, ticket.signal))
    } catch (cause) {
      if (ticket.isCurrent()) {
        detail.value = null
        detailFailure.value = asApiFailure(cause)
      }
    } finally {
      if (ticket.isCurrent()) detailLoading.value = false
    }
  }
  function select(item: S, trigger: HTMLElement) {
    if (options.locked()) return
    resumeKey = ''
    const id = conversationKey(item)
    if (id !== selectedKey.value || !detail.value) {
      clearDetail()
      void readDetail(item)
    }
    void nextTick(() => {
      if (selectedKey.value === id && document.activeElement === trigger)
        detailAnchor.value?.focus()
    })
  }
  function closeDetail() {
    if (options.locked()) return
    const rowId = detailId + '-' + selectedKey.value
    resumeKey = ''
    clearDetail()
    void nextTick(() => (document.getElementById(rowId) ?? listHeading.value)?.focus())
  }
  function retryDetail() {
    if (options.locked() || !selected.value) return
    if (detailUnavailable.value) return void navigate(page.value, true)
    detailAnchor.value?.focus({ preventScroll: true })
    void readDetail(selected.value)
  }
  async function load(
    target = page.value,
    keepOutsidePage = false,
    focusFrom: Element | null = null,
  ) {
    if (!opened.value || !options.available() || options.locked()) return
    refreshAfterUnlock = false
    const ticket = listScope.begin()
    page.value = target
    loading.value = true
    error.value = ''
    try {
      const result = ticket.accept(await readAvailablePage(target, ticket.signal, options.list))
      page.value = result.page
      items.value = result.items
      total.value = result.total
      if (options.ownLocked()) {
        refreshAfterUnlock = true
        return
      }
      const key = resumeKey || selectedKey.value
      const row = result.items.find((item) => conversationKey(item) === key)
      if (
        row &&
        (resumeKey || (selected.value && !matchesSnapshot(row, detail.value ?? selected.value)))
      ) {
        void readDetail(row)
      } else if (key && !row && !keepOutsidePage) clearDetail()
      resumeKey = ''
    } catch (cause) {
      if (!ticket.isCurrent()) return
      const failure = asApiFailure(cause)
      error.value = readFailureMessage(failure)
      if (!canKeepReadSnapshot(failure)) {
        items.value = []
        total.value = null
        resumeKey = ''
        if (options.ownLocked()) refreshAfterUnlock = true
        else clearDetail()
      }
    } finally {
      if (ticket.isCurrent()) {
        loading.value = false
        if (focusFrom) {
          await nextTick()
          if (
            ticket.isCurrent() &&
            (document.activeElement === focusFrom || document.activeElement === document.body)
          )
            listHeading.value?.focus()
        }
      }
    }
  }
  function navigate(target: number, focusList = false) {
    if (options.locked()) return
    resumeKey = ''
    clearDetail()
    clearList()
    page.value = target
    return load(target, false, focusList ? document.activeElement : null)
  }
  function toggle() {
    if (options.locked()) return
    opened.value = !opened.value
    void navigate(1)
  }
  function updated(value: D) {
    listScope.dispose()
    loading.value = false
    detailScope.dispose()
    selected.value = value
    detail.value = value
    detailFailure.value = null
    detailLoading.value = false
    resumeKey = ''
    // A confirmed rename or branch can legitimately fall outside the current filter.
    void nextTick(() => {
      if (detail.value === value) void load(page.value, true)
    })
  }
  watch(
    options.filters,
    () => {
      if (!options.locked()) return void navigate(1)
      clearList()
      if (!options.ownLocked()) clearDetail()
      resumeKey = ''
      page.value = 1
      refreshAfterUnlock = opened.value
    },
    { flush: 'sync' },
  )
  watch(
    options.generation,
    () => {
      resumeKey = selectedKey.value || resumeKey
      clearList()
      if (options.ownLocked()) {
        // The mounted writer owns the original request until its outcome is known.
        detailScope.dispose()
        detailLoading.value = false
      } else clearDetail()
      refreshAfterUnlock = opened.value
      void load()
    },
    { flush: 'sync' },
  )
  watch(
    options.locked,
    (locked) => {
      if (!locked && refreshAfterUnlock) void load()
    },
    { flush: 'post' },
  )
  onScopeDispose(() => {
    listScope.dispose()
    detailScope.dispose()
  })
  return {
    opened,
    page,
    total,
    items,
    loading,
    error,
    selected,
    selectedKey,
    detail,
    detailLoading,
    detailError,
    detailUnavailable,
    detailId,
    load,
    navigate,
    toggle,
    select,
    closeDetail,
    retryDetail,
    updated,
  }
}
