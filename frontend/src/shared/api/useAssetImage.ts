import { onScopeDispose, shallowRef, watch, type Ref } from 'vue'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
interface ImageApi {
  image(asset: string, signal?: AbortSignal): Promise<Blob>
}

export function useAssetImage(api: ImageApi, asset: Readonly<Ref<string | null>>) {
  const url = shallowRef<string | null>(null)
  const loading = shallowRef(false)
  const error = shallowRef<ApiFailure | null>(null)
  const scope = createRequestScope()
  function revoke() {
    if (url.value) URL.revokeObjectURL(url.value)
    url.value = null
  }
  async function load() {
    const ticket = scope.begin()
    revoke()
    error.value = null
    loading.value = asset.value !== null
    if (!asset.value) return
    try {
      const blob = ticket.accept(await api.image(asset.value, ticket.signal))
      url.value = URL.createObjectURL(blob)
    } catch (failure) {
      if (ticket.isCurrent()) error.value = asApiFailure(failure)
    } finally {
      if (ticket.isCurrent()) loading.value = false
    }
  }
  watch(
    asset,
    () => {
      void load()
    },
    { immediate: true },
  )
  onScopeDispose(() => {
    scope.dispose()
    revoke()
  })
  return { url, loading, error, reload: load }
}
