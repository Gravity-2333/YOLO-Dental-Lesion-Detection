import { onScopeDispose, shallowRef } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import { createRequestScope } from '@/shared/api/requestScope'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import { invalidResponse } from '@/shared/api/validation'
import {
  createAdviceApi,
  matchesAdviceTarget,
  type AdviceRequest,
  type AdviceDetail,
} from './adviceApi'

/** Own one accepted request; later edits must not silently retarget a retry or its result. */
export function useAdviceGeneration(client: Pick<ApiClient, 'request'>) {
  const api = createAdviceApi(client)
  const command = useWriteCommand(api.submit)
  const acceptedId = shallowRef<string | null>(null)
  const detail = shallowRef<AdviceDetail | null>(null)
  const checking = shallowRef(false),
    error = shallowRef<ApiFailure | null>(null)
  const scope = createRequestScope()
  let original: AdviceRequest | null = null
  let disposed = false
  async function refresh() {
    if (disposed || !acceptedId.value || !original) return
    const expected = original
    const ticket = scope.begin()
    checking.value = true
    error.value = null
    try {
      const result = ticket.accept(await api.detail(acceptedId.value, ticket.signal))
      if (!matchesAdviceTarget(result, expected)) return invalidResponse()
      detail.value = result
    } catch (cause) {
      if (ticket.isCurrent()) error.value = asApiFailure(cause)
    } finally {
      if (ticket.isCurrent()) checking.value = false
    }
  }
  async function submit(request: AdviceRequest) {
    if (disposed || command.locked.value || acceptedId.value) return false
    original = {
      task_id: request.task_id,
      image_id: request.image_id,
      model_id: request.model_id,
      target: { ...request.target },
      mode: request.mode ?? 'local',
    }
    const accepted = await command.execute(original)
    if (!accepted || disposed) return false
    acceptedId.value = accepted.advice_id
    await refresh()
    return true
  }
  async function retry() {
    if (disposed || !command.uncertain.value || acceptedId.value) return false
    const accepted = await command.retry()
    if (!accepted || disposed) return false
    acceptedId.value = accepted.advice_id
    await refresh()
    return true
  }
  function reset() {
    if (
      disposed ||
      command.locked.value ||
      checking.value ||
      !detail.value ||
      !['succeeded', 'failed', 'interrupted'].includes(detail.value.status)
    )
      return false
    scope.dispose()
    original = null
    acceptedId.value = null
    detail.value = null
    error.value = null
    return true
  }
  onScopeDispose(() => {
    disposed = true
    scope.dispose()
    original = null
  })
  return { command, acceptedId, detail, checking, error, submit, retry, refresh, reset }
}
