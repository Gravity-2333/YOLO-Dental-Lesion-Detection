import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
import { readFailureMessage, type ApiFailure } from '@/shared/api/errors'
export type ReportsApi = ReturnType<typeof createReportsApi>
export type ReportLifecycleState = components['schemas']['ReportLifecycleState']
export type ReportDetail = components['schemas']['ReportDetail']
export type ReportRequest = components['schemas']['ReportRequest']
export type BatchReportRequest = components['schemas']['BatchReportRequest']
const media: Record<string, string> = {
  zip: 'application/zip',
  png: 'image/png',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
}
export function canDownloadReport(report: ReportDetail) {
  return report.status === 'succeeded' && Object.hasOwn(media, report.format)
}
export function reportVersion(target: ReportRequest['target']) {
  return target.source === 'reviewed' ? target.revision_id : target.raw_version
}
export function batchImageLabel(report: ReportDetail, imageId: string) {
  const outcome = report.batch_outcomes?.find((item) => item.image_id === imageId)
  return outcome ? `第 ${outcome.ordinal + 1} 张影像` : '影像'
}
export function reportDownloadMessage(error: ApiFailure) {
  return error.code === 'capability_unavailable'
    ? '暂时无法读取这份报告文件。可以重试下载，或在主机上检查报告文件。'
    : readFailureMessage(error)
}
export function createReportsApi(client: Pick<ApiClient, 'request'>) {
  return {
    submitBatch(body: BatchReportRequest, key: string, signal?: AbortSignal) {
      return client.request('/reports/batch', {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode: (value) => decodeSchema('ReportAccepted', value),
      })
    },
    submit(body: ReportRequest, key: string, signal?: AbortSignal) {
      return client.request('/reports', {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode: (value) => decodeSchema('ReportAccepted', value),
      })
    },
    detail(reportId: string, signal?: AbortSignal) {
      if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(reportId)) return invalidResponse()
      return client.request(`/reports/${reportId}`, {
        signal,
        decode(value) {
          const result = decodeSchema('ReportDetail', value)
          return result.report_id === reportId ? result : invalidResponse()
        },
      })
    },
    list(page: number, signal?: AbortSignal, trashed = false) {
      return client.request('/reports', {
        query: { page, page_size: 20, trashed },
        signal,
        decode(value) {
          const result = decodeSchema('Page_ReportDetail_', value)
          if (
            result.page !== page ||
            result.page_size !== 20 ||
            result.items.length > 20 ||
            new Set(result.items.map((item) => item.report_id)).size !== result.items.length
          )
            return invalidResponse()
          return result
        },
      })
    },
    lifecycle(reportId: string, signal?: AbortSignal) {
      if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(reportId)) return invalidResponse()
      return client.request(`/reports/${reportId}/lifecycle`, {
        signal,
        decode(value) {
          const result = decodeSchema('ReportLifecycleState', value)
          return result.report_id === reportId ? result : invalidResponse()
        },
      })
    },
    recycle(
      reportId: string,
      body: components['schemas']['ReportLifecycleRequest'],
      signal?: AbortSignal,
    ) {
      if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(reportId)) return invalidResponse()
      return client.request(`/reports/${reportId}/lifecycle`, {
        method: 'POST',
        protection: 'lease',
        body,
        signal,
        decode(value) {
          const result = decodeSchema('ReportLifecycleState', value)
          if (
            result.report_id !== reportId ||
            result.state !== (body.trashed ? 'trashed' : 'active') ||
            result.revision !== body.expected_revision + 1
          )
            return invalidResponse()
          return result
        },
      })
    },
    download(report: ReportDetail, signal?: AbortSignal) {
      if (
        !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(report.report_id) ||
        !canDownloadReport(report)
      )
        return invalidResponse()
      return client.request(`/reports/${report.report_id}/download`, {
        response: 'report',
        timeoutMs: 120_000,
        signal,
        decode(value) {
          return value instanceof Blob && value.type === media[report.format]
            ? value
            : invalidResponse()
        },
      })
    },
  }
}
