import { onScopeDispose, shallowRef, watch, type Ref } from 'vue'
import { ApiFailure, asApiFailure } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
import type { ReviewContext, ReviewContextApi, ReviewSelection } from './reviewContextApi'

export function useReviewLoader(
  api: ReviewContextApi,
  selection: Readonly<Ref<ReviewSelection | null>>,
  generation: Readonly<Ref<number>>,
) {
  const context = shallowRef<(ReviewContext & { image: HTMLImageElement }) | null>(null)
  const loading = shallowRef(false)
  const error = shallowRef<ApiFailure | null>(null)
  const scope = createRequestScope()
  let release: (() => void) | null = null
  async function load() {
    const ticket = scope.begin()
    release?.()
    release = null
    context.value = null
    error.value = null
    const selected = selection.value ? Object.freeze({ ...selection.value }) : null
    loading.value = selected !== null
    if (!selected) return
    let cleanup: (() => void) | null = null
    try {
      const metadata = ticket.accept(await api.load(selected, ticket.signal))
      const blob = ticket.accept(await api.image(selected.imageId, ticket.signal))
      const image = new Image()
      const url = URL.createObjectURL(blob)
      let released = false
      cleanup = () => {
        if (released) return
        released = true
        image.src = ''
        URL.revokeObjectURL(url)
      }
      release = cleanup
      image.decoding = 'async'
      image.src = url
      try {
        await image.decode()
      } catch {
        throw new ApiFailure('protocol', 'image_decode_failed')
      }
      ticket.accept(image)
      if (
        image.naturalWidth !== metadata.original.width ||
        image.naturalHeight !== metadata.original.height
      )
        throw new ApiFailure('protocol', 'image_dimensions_mismatch')
      context.value = Object.freeze({ ...metadata, image })
    } catch (failure) {
      cleanup?.()
      if (ticket.isCurrent()) {
        release = null
        error.value = asApiFailure(failure)
      }
    } finally {
      if (ticket.isCurrent()) loading.value = false
    }
  }
  watch(
    () => [
      selection.value?.patientId,
      selection.value?.taskId,
      selection.value?.imageId,
      selection.value?.modelId,
      selection.value?.rawVersion,
      selection.value?.caseId,
      generation.value,
    ],
    () => {
      void load()
    },
    { immediate: true },
  )
  onScopeDispose(() => {
    scope.dispose()
    release?.()
    release = null
    context.value = null
    loading.value = false
  })
  return { context, loading, error, reload: load }
}
