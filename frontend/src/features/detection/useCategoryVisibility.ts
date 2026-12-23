import { computed, onScopeDispose, shallowRef, watch, type Ref } from 'vue'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
import { invalidResponse } from '@/shared/api/validation'
import type { DetectionApi, RawResult } from './detectionApi'

export interface VisibilityContext {
  task: string
  image: string
  model: string
  version: string
}
type Category = RawResult['predictions'][number]['category']

export function useCategoryVisibility(
  api: DetectionApi,
  context: Readonly<Ref<VisibilityContext | null>>,
  enabled: Readonly<Ref<boolean>>,
) {
  const raw = shallowRef<RawResult | null>(null)
  const selected = shallowRef<readonly Category[]>([])
  const categories = computed(() => [
    ...new Set(raw.value?.predictions.map((box) => box.category) ?? []),
  ])
  const filtered = computed(
    () =>
      raw.value !== null && categories.value.some((category) => !selected.value.includes(category)),
  )
  const reading = shallowRef(false)
  const readError = shallowRef<ApiFailure | null>(null)
  const rawScope = createRequestScope()
  const previewScope = createRequestScope()
  const url = shallowRef<string | null>(null)
  const loading = shallowRef(false)
  const error = shallowRef<ApiFailure | null>(null)

  function revoke() {
    if (url.value) URL.revokeObjectURL(url.value)
    url.value = null
  }
  async function read() {
    const ticket = rawScope.begin()
    const current = context.value
    reading.value = !!current && enabled.value
    readError.value = null
    if (!current || !enabled.value) return
    try {
      const result = ticket.accept(
        await api.raw(current.task, current.image, current.model, ticket.signal),
      )
      if (result.raw_version !== current.version) return invalidResponse()
      raw.value = result
      selected.value = categories.value
    } catch (failure) {
      if (ticket.isCurrent()) readError.value = asApiFailure(failure)
    } finally {
      if (ticket.isCurrent()) reading.value = false
    }
  }
  async function preview() {
    const ticket = previewScope.begin()
    revoke()
    error.value = null
    const current = context.value
    loading.value = !!current && enabled.value && filtered.value
    if (!current || !loading.value) return
    const visible = [...selected.value]
    try {
      const blob = ticket.accept(
        await api.visualization(
          current.task,
          current.image,
          current.model,
          current.version,
          visible,
          ticket.signal,
        ),
      )
      url.value = URL.createObjectURL(blob)
    } catch (failure) {
      if (ticket.isCurrent()) error.value = asApiFailure(failure)
    } finally {
      if (ticket.isCurrent()) loading.value = false
    }
  }
  const identity = [
    () => context.value?.task,
    () => context.value?.image,
    () => context.value?.model,
    () => context.value?.version,
  ]
  watch(identity, () => {
    rawScope.dispose()
    raw.value = null
    selected.value = []
    readError.value = null
    reading.value = false
    if (enabled.value) void read()
  })
  watch(
    enabled,
    (value) => {
      if (value && !raw.value) void read()
      else if (!value) {
        rawScope.begin()
        reading.value = false
      }
    },
    { immediate: true },
  )
  watch([enabled, selected, filtered], () => {
    void preview()
  })
  onScopeDispose(() => {
    rawScope.dispose()
    previewScope.dispose()
    revoke()
  })
  function toggle(category: Category) {
    selected.value = selected.value.includes(category)
      ? selected.value.filter((value) => value !== category)
      : [...selected.value, category]
  }
  return {
    categories,
    selected,
    filtered,
    reading,
    readError,
    read,
    toggle,
    url,
    loading,
    error,
    reload: preview,
  }
}
