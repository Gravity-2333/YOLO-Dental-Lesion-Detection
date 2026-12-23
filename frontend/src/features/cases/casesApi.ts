import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
export type CaseLifecycleState = components['schemas']['CaseLifecycleState']
export type Patient = components['schemas']['Patient']
export type CaseSummary = components['schemas']['CaseSummary']
export type CaseDetail = components['schemas']['CaseDetail']
export type CaseFilterOptions = components['schemas']['CaseFilterOptions']
export interface CaseFilters {
  category?: CaseFilterOptions['categories'][number]['value']
  attention?: CaseFilterOptions['attention_levels'][number]['value']
  date_from?: string
  date_to?: string
}
export interface CaseSearch {
  keyword: string
  filters: CaseFilters
}
function resource(value: string) {
  return /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value) ? value : invalidResponse()
}
export function createCasesApi(client: Pick<ApiClient, 'request'>) {
  return {
    filterOptions(signal?: AbortSignal) {
      return client.request('/cases/filter-options', {
        signal,
        decode: (value) => decodeSchema('CaseFilterOptions', value),
      })
    },
    list(
      page: number,
      signal?: AbortSignal,
      patient?: string,
      keyword = '',
      trashed = false,
      filters: CaseFilters = {},
    ) {
      return client.request('/cases', {
        query: {
          page,
          page_size: 20,
          patient_id: patient ? resource(patient) : undefined,
          keyword,
          trashed,
          category: filters.category,
          attention: filters.attention,
          date_from: filters.date_from,
          date_to: filters.date_to,
        },
        signal,
        decode(value) {
          const result = decodeSchema('Page_CaseSummary_', value)
          if (
            result.page !== page ||
            result.page_size !== 20 ||
            result.items.length > 20 ||
            (patient !== undefined && result.items.some((item) => item.patient_id !== patient)) ||
            new Set(result.items.map((item) => item.case_id)).size !== result.items.length
          )
            return invalidResponse()
          return result
        },
      })
    },
    patients(page: number, signal?: AbortSignal, keyword = '') {
      return client.request('/patients', {
        query: { page, page_size: 20, include_archived: true, keyword: keyword || undefined },
        signal,
        decode(value) {
          const result = decodeSchema('Page_Patient_', value)
          if (
            result.page !== page ||
            result.page_size !== 20 ||
            result.items.length > 20 ||
            new Set(result.items.map((item) => item.patient_id)).size !== result.items.length
          )
            return invalidResponse()
          return result
        },
      })
    },
    patient(patientId: string, signal?: AbortSignal) {
      return client.request(`/patients/${resource(patientId)}`, {
        signal,
        decode(value) {
          const result = decodeSchema('Patient', value)
          return result.patient_id === patientId ? result : invalidResponse()
        },
      })
    },
    updatePatient(
      patientId: string,
      body: components['schemas']['PatientUpdateRequest'],
      key: string,
      signal?: AbortSignal,
    ) {
      return client.request(`/patients/${resource(patientId)}`, {
        method: 'PUT',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode(value) {
          const result = decodeSchema('Patient', value)
          return result.patient_id === patientId ? result : invalidResponse()
        },
      })
    },
    archivePatient(
      patientId: string,
      body: components['schemas']['PatientArchiveRequest'],
      key: string,
      signal?: AbortSignal,
    ) {
      return client.request(`/patients/${resource(patientId)}/archive`, {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode(value) {
          const result = decodeSchema('Patient', value)
          return result.patient_id === patientId && result.archived === body.archived
            ? result
            : invalidResponse()
        },
      })
    },
    detail(
      selected: Pick<CaseSummary, 'case_id' | 'patient_id' | 'task_id'>,
      signal?: AbortSignal,
    ) {
      return client.request(`/cases/${resource(selected.case_id)}`, {
        signal,
        decode(value) {
          const result = decodeSchema('CaseDetail', value)
          if (
            result.case_id !== selected.case_id ||
            result.patient_id !== selected.patient_id ||
            result.task_id !== selected.task_id
          )
            return invalidResponse()
          return result
        },
      })
    },
    lifecycle(caseId: string, signal?: AbortSignal) {
      return client.request(`/cases/${resource(caseId)}/lifecycle`, {
        signal,
        decode(value) {
          const result = decodeSchema('CaseLifecycleState', value)
          return result.case_id === caseId ? result : invalidResponse()
        },
      })
    },
    recycle(
      caseId: string,
      body: components['schemas']['CaseLifecycleRequest'],
      signal?: AbortSignal,
    ) {
      return client.request(`/cases/${resource(caseId)}/lifecycle`, {
        method: 'POST',
        protection: 'lease',
        body,
        signal,
        decode(value) {
          const result = decodeSchema('CaseLifecycleState', value)
          if (
            result.case_id !== caseId ||
            result.revision !== body.expected_revision + 1 ||
            result.state !== (body.trashed ? 'trashed' : 'active')
          )
            return invalidResponse()
          return result
        },
      })
    },
    image(asset: string, signal?: AbortSignal) {
      return client.request(`/assets/${resource(asset)}`, {
        response: 'image',
        signal,
        timeoutMs: 60_000,
        decode: (value) => (value instanceof Blob ? value : invalidResponse()),
      })
    },
  }
}
export type CasesApi = ReturnType<typeof createCasesApi>

export type CaseLocation = CaseLifecycleState['state'] | 'unconfirmed'

// A readable snapshot alone does not establish that the case can be edited.
export async function readCaseLocation(
  api: Pick<CasesApi, 'lifecycle'>,
  caseId: string,
  signal: AbortSignal,
): Promise<CaseLocation> {
  try {
    return (await api.lifecycle(caseId, signal)).state
  } catch {
    return 'unconfirmed'
  }
}
