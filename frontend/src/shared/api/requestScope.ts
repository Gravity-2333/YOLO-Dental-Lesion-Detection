import { ApiFailure } from './errors'

// A page owns one scope per independently switchable patient/image/model context.
export function createRequestScope() {
  let generation = 0
  let current: AbortController | null = null
  return {
    begin() {
      current?.abort()
      current = new AbortController()
      const controller = current
      const version = ++generation
      return {
        signal: controller.signal,
        isCurrent: () => generation === version && !controller.signal.aborted,
        accept<T>(value: T): T {
          if (generation !== version || controller.signal.aborted)
            throw new ApiFailure('cancelled', 'context_changed')
          return value
        },
      }
    },
    dispose() {
      generation++
      current?.abort()
      current = null
    },
  }
}
