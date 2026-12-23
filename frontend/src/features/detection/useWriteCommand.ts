import { watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useWriteCommand as useApiWriteCommand } from '@/shared/api/useWriteCommand'
import type { ApiFailure } from '@/shared/api/errors'
import { DetectionSourceError } from './detectionApi'

export function rejectedDetectionAdmission(failure: ApiFailure) {
  return failure instanceof DetectionSourceError || rejectedDetectionConfiguration(failure)
}

export function rejectedDetectionConfiguration(failure: ApiFailure) {
  // These two task responses come from preparation, before the task or its receipt is stored.
  return (
    failure.kind === 'http' &&
    failure.status === 503 &&
    (failure.code === 'model_unavailable' || failure.code === 'cuda_unavailable')
  )
}

export function useWriteCommand<B, R>(
  send: (body: B, key: string, signal: AbortSignal) => Promise<R>,
  rejectedBeforeWrite?: (failure: ApiFailure) => boolean,
) {
  const command = useApiWriteCommand(send, rejectedBeforeWrite)
  onBeforeRouteLeave(() => !command.locked.value)
  onBeforeRouteUpdate(() => !command.locked.value)

  function warnUnload(event: BeforeUnloadEvent) {
    event.preventDefault()
    event.returnValue = ''
  }
  watch(
    command.locked,
    (locked, _, onCleanup) => {
      if (!locked) return
      window.addEventListener('beforeunload', warnUnload)
      onCleanup(() => window.removeEventListener('beforeunload', warnUnload))
    },
    { flush: 'sync' },
  )
  return command
}
