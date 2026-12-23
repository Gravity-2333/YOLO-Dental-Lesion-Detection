import { onScopeDispose, readonly, shallowRef } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import { createRequestScope } from '@/shared/api/requestScope'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import { invalidResponse } from '@/shared/api/validation'
import { createReportsApi, type ReportDetail, type ReportRequest } from './reportsApi'
import { useReportPolling } from './useReportPolling'

/** One immutable generation request; transport retry never switches target or format. */
export function useReportGeneration(client: Pick<ApiClient, 'request'>) {
  const api = createReportsApi(client)
  const command = useWriteCommand(api.submit)
  const acceptedId = shallowRef<string | null>(null)
  const detail = shallowRef<ReportDetail | null>(null)
  const checking = shallowRef(false)
  const error = shallowRef<ApiFailure | null>(null)
  const scope = createRequestScope()
  const original = shallowRef<ReportRequest | null>(null)
  let disposed = false
  async function refresh() {
    if (!acceptedId.value || !original.value || disposed) return
    const expected = original.value
    const ticket = scope.begin()
    checking.value = true
    error.value = null
    try {
      const result = ticket.accept(await api.detail(acceptedId.value, ticket.signal))
      if (
        result.capability !== 'version_bound' ||
        result.task_id !== expected.task_id ||
        result.image_id !== expected.image_id ||
        result.model_id !== expected.model_id ||
        result.format !== expected.format ||
        (result.advice_id ?? null) !== (expected.advice_id ?? null) ||
        !result.target ||
        result.target.source !== expected.target.source
      )
        return invalidResponse()
      if (expected.target.source === 'raw') {
        if (
          result.target.source !== 'raw' ||
          result.target.raw_version !== expected.target.raw_version
        )
          return invalidResponse()
      } else if (
        result.target.source !== 'reviewed' ||
        result.target.revision_id !== expected.target.revision_id
      )
        return invalidResponse()
      detail.value = result
    } catch (cause) {
      if (ticket.isCurrent()) error.value = asApiFailure(cause)
    } finally {
      if (ticket.isCurrent()) checking.value = false
    }
  }
  useReportPolling(detail, checking, error, refresh)
  async function submit(request: ReportRequest) {
    if (disposed || command.locked.value || acceptedId.value) return false
    original.value = {
      task_id: request.task_id,
      image_id: request.image_id,
      model_id: request.model_id,
      format: request.format,
      target: { ...request.target },
      ...(request.advice_id !== undefined ? { advice_id: request.advice_id } : {}),
    }
    const accepted = await command.execute(original.value)
    if (!accepted || disposed) return false
    acceptedId.value = accepted.report_id
    await refresh()
    return true
  }
  async function retry() {
    if (disposed || !command.uncertain.value || acceptedId.value) return false
    const accepted = await command.retry()
    if (!accepted || disposed) return false
    acceptedId.value = accepted.report_id
    await refresh()
    return true
  }
  onScopeDispose(() => {
    disposed = true
    scope.dispose()
    original.value = null
  })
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
    original.value = null
    acceptedId.value = null
    detail.value = null
    error.value = null
    return true
  }
  return {
    command,
    original: readonly(original),
    acceptedId,
    detail,
    checking,
    error,
    submit,
    retry,
    refresh,
    reset,
  }
}
