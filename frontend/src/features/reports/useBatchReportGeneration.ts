import { onScopeDispose, shallowRef } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import { createRequestScope } from '@/shared/api/requestScope'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import { invalidResponse } from '@/shared/api/validation'
import { createReportsApi, type BatchReportRequest, type ReportDetail } from './reportsApi'
import { useReportPolling } from './useReportPolling'

function matches(result: ReportDetail, expected: BatchReportRequest) {
  if (
    result.capability !== 'batch_version_bound' ||
    result.task_id !== expected.task_id ||
    result.format !== expected.format ||
    result.batch_results?.length !== expected.selections.length
  )
    return false
  return expected.selections.every((selection, index) => {
    const item = result.batch_results?.[index]
    if (
      !item ||
      item.image_id !== selection.image_id ||
      item.model_id !== selection.model_id ||
      (item.advice_id ?? null) !== (selection.advice_id ?? null)
    )
      return false
    return selection.target.source === 'raw'
      ? item.target.source === 'raw' &&
          item.target.raw_version === selection.target.raw_version &&
          item.raw_version === selection.target.raw_version
      : item.target.source === 'reviewed' &&
          item.target.revision_id === selection.target.revision_id
  })
}

/** Preserve all selected versions, advice IDs and the original retry key. */
export function useBatchReportGeneration(client: Pick<ApiClient, 'request'>) {
  const api = createReportsApi(client)
  const command = useWriteCommand(api.submitBatch)
  const acceptedId = shallowRef<string | null>(null)
  const detail = shallowRef<ReportDetail | null>(null)
  const checking = shallowRef(false)
  const error = shallowRef<ApiFailure | null>(null)
  const scope = createRequestScope()
  let original: BatchReportRequest | null = null
  let disposed = false
  async function refresh() {
    if (!acceptedId.value || !original || disposed) return
    const expected = original
    const ticket = scope.begin()
    checking.value = true
    error.value = null
    try {
      const result = ticket.accept(await api.detail(acceptedId.value, ticket.signal))
      if (!matches(result, expected)) return invalidResponse()
      detail.value = result
    } catch (cause) {
      if (ticket.isCurrent()) error.value = asApiFailure(cause)
    } finally {
      if (ticket.isCurrent()) checking.value = false
    }
  }
  useReportPolling(detail, checking, error, refresh)
  async function submit(request: BatchReportRequest) {
    if (disposed || command.locked.value || acceptedId.value) return false
    // Explicit plain DTO: structuredClone in useWriteCommand must not receive Vue proxies.
    original = {
      task_id: request.task_id,
      format: request.format,
      selections: request.selections.map((item) => ({
        image_id: item.image_id,
        model_id: item.model_id,
        target: { ...item.target },
        ...(item.advice_id ? { advice_id: item.advice_id } : {}),
      })),
    }
    const accepted = await command.execute(original)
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
