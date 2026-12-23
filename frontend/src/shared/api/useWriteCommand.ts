import { resourceId } from '../resourceId'
import { computed, onScopeDispose, shallowRef } from 'vue'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'

// These failures can occur before the server looks up the original receipt.
function retryBlocked(failure: ApiFailure) {
  return (
    failure.kind === 'client' ||
    (failure.kind === 'http' &&
      [
        'authentication_required',
        'csrf_invalid',
        'operation_forbidden',
        'client_version_mismatch',
        'lease_conflict',
        'maintenance_conflict',
        'rate_limited',
        'http_error',
      ].includes(failure.code))
  )
}

// Each instance owns one user action. Retrying reuses the original body and key.
export function useWriteCommand<B, R>(
  send: (body: B, key: string, signal: AbortSignal) => Promise<R>,
  rejectedBeforeWrite?: (failure: ApiFailure) => boolean,
) {
  const busy = shallowRef(false)
  const error = shallowRef<ApiFailure | null>(null)
  const uncertain = shallowRef(false)
  let original: { body: B; key: string } | null = null
  const lifetime = new AbortController()
  async function run(): Promise<R | null> {
    if (!original || busy.value || lifetime.signal.aborted) return null
    busy.value = true
    error.value = null
    try {
      const result = await send(original.body, original.key, lifetime.signal)
      if (lifetime.signal.aborted) return null
      original = null
      uncertain.value = false
      return result
    } catch (failure) {
      if (lifetime.signal.aborted) return null
      const known = asApiFailure(failure)
      error.value = known
      if (uncertain.value && retryBlocked(known)) return null
      // Only an explicit rejection can release the original request after a server error.
      if (
        known.kind === 'client' ||
        (known.kind === 'http' &&
          known.status !== null &&
          ((known.status >= 400 && known.status < 500) || rejectedBeforeWrite?.(known)))
      ) {
        original = null
        uncertain.value = false
      } else uncertain.value = true
      return null
    } finally {
      if (!lifetime.signal.aborted) busy.value = false
    }
  }
  onScopeDispose(() => {
    lifetime.abort()
    original = null
  })
  return {
    busy,
    error,
    uncertain,
    locked: computed(() => busy.value || uncertain.value),
    execute(body: B) {
      if (original || busy.value || lifetime.signal.aborted) return Promise.resolve(null)
      original = { body: structuredClone(body), key: resourceId() }
      return run()
    },
    retry: run,
  }
}
