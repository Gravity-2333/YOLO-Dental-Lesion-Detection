import type { ApiClient } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
import { createCasesApi } from '@/features/cases/casesApi'

export type Patient = components['schemas']['Patient']
export type ModelCatalog = components['schemas']['ModelCatalog']
export type DetectionRequest = components['schemas']['DetectionRequest']
export type RedetectionRequest = components['schemas']['RedetectionRequest']
export type TaskDetail = components['schemas']['TaskDetail']
export type TaskItem = components['schemas']['TaskItemState']
export type TaskModel = components['schemas']['TaskModelResult']
export type CaseDetail = components['schemas']['CaseDetail']
export type RawResult = components['schemas']['RawResult']

export class DetectionSourceError extends ApiFailure {
  constructor(
    error: ApiFailure,
    readonly ordinals: number[],
  ) {
    super('http', error.code, error.status, error.requestId, error.retryAfterSeconds)
  }
}

function sourceRejection(error: unknown, submitted: number[]) {
  if (!(error instanceof ApiFailure) || error.kind !== 'http') return error
  if (
    !(error.status === 404 && error.code === 'resource_not_found') &&
    !(error.status === 503 && error.code === 'capability_unavailable')
  )
    return error
  // A generic 503 may precede receipt lookup. Release the request only if the
  // host identified concrete inputs from this exact submission during admission.
  const value = error.details.unavailable_ordinals
  if (typeof value !== 'string' || !/^[1-4]?\d(?:,[1-4]?\d){0,49}$/.test(value)) return error
  const ordinals = value.split(',').map(Number)
  if (new Set(ordinals).size !== ordinals.length || !ordinals.every((id) => submitted.includes(id)))
    return error
  return new DetectionSourceError(error, ordinals)
}

function resource(value: string): string {
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value)) return invalidResponse()
  return value
}

function taskResponse(value: unknown, task: string): TaskDetail {
  const result = decodeSchema('TaskDetail', value)
  if (result.task_id !== task) return invalidResponse()
  return result
}

export function createDetectionApi(client: Pick<ApiClient, 'request'>) {
  const cases = createCasesApi(client)
  async function submitTask(
    body: DetectionRequest | RedetectionRequest,
    key: string,
    signal?: AbortSignal,
    source?: string,
  ) {
    const path = source === undefined ? '/tasks' : `/tasks/${resource(source)}/redetections`
    try {
      return await client.request(path, {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        timeoutMs: 120_000,
        signal,
        decode(value) {
          const result = decodeSchema('TaskAccepted', value)
          return result.task_id !== source ? result : invalidResponse()
        },
      })
    } catch (error) {
      const submitted =
        'item_ordinals' in body ? body.item_ordinals : body.upload_ids.map((_, i) => i)
      throw sourceRejection(error, submitted)
    }
  }
  const review = (task: string, image: string, model: string) =>
    `/reviews/${resource(task)}/${resource(image)}/${resource(model)}`
  return {
    patient: cases.patient,
    lifecycle: cases.lifecycle,
    patients(page = 1, signal?: AbortSignal, keyword = '') {
      return client.request('/patients', {
        query: { page, page_size: 50, keyword: keyword || undefined },
        signal,
        decode(value) {
          const result = decodeSchema('Page_Patient_', value)
          if (
            result.page !== page ||
            result.page_size !== 50 ||
            result.items.length > 50 ||
            result.items.some((patient) => patient.archived) ||
            new Set(result.items.map((patient) => patient.patient_id)).size !== result.items.length
          )
            return invalidResponse()
          return result
        },
      })
    },
    createPatient(
      body: components['schemas']['PatientWriteRequest'],
      key: string,
      signal?: AbortSignal,
    ) {
      return client.request('/patients', {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode: (value) => decodeSchema('Patient', value),
      })
    },
    models(signal?: AbortSignal) {
      return client.request('/models', {
        signal,
        decode: (value) => decodeSchema('ModelCatalog', value),
      })
    },
    upload(files: readonly File[], signal?: AbortSignal) {
      const data = new FormData()
      for (const file of files) data.append('files', file, file.name)
      return client.request('/uploads', {
        method: 'POST',
        protection: 'lease',
        upload: data,
        timeoutMs: 120_000,
        signal,
        decode: (value) => {
          const result = decodeSchema('UploadBatch', value)
          if (
            result.items.length !== files.length ||
            result.items.some(
              (item, index) =>
                item.index !== index || (item.upload == null) === (item.error_code == null),
            )
          )
            return invalidResponse()
          return result
        },
      })
    },
    submit(body: DetectionRequest, key: string, signal?: AbortSignal) {
      return submitTask(body, key, signal)
    },
    redetect(source: string, body: RedetectionRequest, key: string, signal?: AbortSignal) {
      return submitTask(body, key, signal, source)
    },
    task(task: string, signal?: AbortSignal) {
      return client.request(`/tasks/${resource(task)}`, {
        signal,
        decode: (value) => taskResponse(value, task),
      })
    },
    tasks(patient: string | undefined, page = 1, signal?: AbortSignal) {
      return client.request('/tasks', {
        query: { patient_id: patient, page, page_size: 20 },
        signal,
        decode: (value) => {
          const result = decodeSchema('Page_TaskDetail_', value)
          if (
            result.page !== page ||
            result.page_size !== 20 ||
            result.items.length > 20 ||
            new Set(result.items.map((item) => item.task_id)).size !== result.items.length ||
            (patient && result.items.some((item) => item.patient_id !== patient))
          )
            return invalidResponse()
          return result
        },
      })
    },
    cancel(task: string, signal?: AbortSignal) {
      return client.request(`/tasks/${resource(task)}/cancel`, {
        method: 'POST',
        protection: 'lease',
        signal,
        decode: (value) => taskResponse(value, task),
      })
    },
    raw(task: string, image: string, model: string, signal?: AbortSignal) {
      return client.request(`${review(task, image, model)}/raw`, {
        signal,
        decode: (value) => {
          const result = decodeSchema('RawResult', value)
          if (result.task_id !== task || result.image_id !== image || result.model_id !== model)
            return invalidResponse()
          return result
        },
      })
    },
    formal(task: string, image: string, model: string, signal?: AbortSignal) {
      return client.request(`${review(task, image, model)}/formal`, {
        signal,
        decode: (value) => decodeSchema('FormalResult', value),
      })
    },
    visualization(
      task: string,
      image: string,
      model: string,
      rawVersion: string,
      categories: readonly RawResult['predictions'][number]['category'][],
      signal?: AbortSignal,
    ) {
      return client.request(`${review(task, image, model)}/visualization`, {
        query: { raw_version: resource(rawVersion), categories: categories.join(',') },
        response: 'image',
        signal,
        timeoutMs: 60_000,
        decode: (value) => (value instanceof Blob ? value : invalidResponse()),
      })
    },
    draft(task: string, image: string, model: string, signal?: AbortSignal) {
      return client.request(`${review(task, image, model)}/draft`, {
        signal,
        decode: (value) => decodeSchema('DraftState', value),
      })
    },
    save(body: components['schemas']['SaveCaseRequest'], key: string, signal?: AbortSignal) {
      return client.request('/cases', {
        method: 'POST',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode: (value) => {
          const result = decodeSchema('CaseSummary', value)
          if (result.task_id !== body.task_id) return invalidResponse()
          return result
        },
      })
    },
    case(caseId: string, signal?: AbortSignal) {
      return client.request(`/cases/${resource(caseId)}`, {
        signal,
        decode: (value) => {
          const result = decodeSchema('CaseDetail', value)
          if (result.case_id !== caseId) return invalidResponse()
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

export type DetectionApi = ReturnType<typeof createDetectionApi>
