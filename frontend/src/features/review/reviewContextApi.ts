import type { ApiClient } from '@/shared/api/client'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { ApiFailure } from '@/shared/api/errors'
import type { components } from '@/shared/api/generated/schema'
import { invalidResponse } from '@/shared/api/validation'
import { createReviewApi } from './reviewApi'
import { documentFromSeed } from './reviewDocument'
import { createCasesApi } from '@/features/cases/casesApi'

export type ReviewSelection = Readonly<{
  caseId?: string
  patientId: string
  taskId: string
  imageId: string
  modelId: string
  rawVersion: string
}>
type TaskDetail = components['schemas']['TaskDetail']
function resource(value: string) {
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value)) return invalidResponse()
  return value
}
async function optional<T>(request: Promise<T>): Promise<T | null> {
  try {
    return await request
  } catch (error) {
    if (error instanceof ApiFailure && error.kind === 'http' && error.status === 404) return null
    throw error
  }
}
export function createReviewContextApi(client: Pick<ApiClient, 'request'>) {
  function checkedSelection(selection: ReviewSelection) {
    const selected = Object.freeze({ ...selection })
    for (const value of Object.values(selected)) resource(value)
    return selected
  }
  function readTask(taskId: string, signal: AbortSignal) {
    return client.request(`/tasks/${resource(taskId)}`, {
      signal,
      decode: (value) => decodeSchema('TaskDetail', value),
    })
  }
  async function resultRefs(selected: ReviewSelection, task: TaskDetail, signal: AbortSignal) {
    if (task.task_id !== selected.taskId || task.patient_id !== selected.patientId)
      return invalidResponse()
    // Imported snapshots predate the task queue. Their published case binds the model versions.
    if (selected.caseId && !task.items.length && !task.model_ids?.length) {
      const saved = await createCasesApi(client).detail(
        { case_id: selected.caseId, patient_id: selected.patientId, task_id: selected.taskId },
        signal,
      )
      if (
        saved.capability !== 'snapshot' ||
        saved.image_id !== selected.imageId ||
        saved.original_asset_id !== selected.imageId
      )
        return invalidResponse()
      return { models: saved.models ?? [], caseId: saved.case_id }
    }
    if (task.model_ids && !task.model_ids.includes(selected.modelId)) return invalidResponse()
    const items = task.items.filter((item) => item.image_id === selected.imageId)
    const item = items[0]
    if (items.length !== 1 || !item || !['succeeded', 'partial'].includes(item.status))
      return invalidResponse()
    const caseId = item.result_refs?.case_id ?? null
    if (selected.caseId && selected.caseId !== caseId) return invalidResponse()
    return { models: item.result_refs?.models ?? [], caseId }
  }
  async function readContext(selected: ReviewSelection, task: TaskDetail, signal: AbortSignal) {
    if (signal.aborted) throw new ApiFailure('cancelled', 'context_changed')
    const { models, caseId } = await resultRefs(selected, task, signal)
    const refs = models.filter((model) => model.model_id === selected.modelId)
    if (refs.length !== 1 || refs[0]?.raw_version !== selected.rawVersion) return invalidResponse()
    const route = `/reviews/${selected.taskId}/${selected.imageId}/${selected.modelId}`
    const raw = await client.request(`${route}/raw`, {
      signal,
      decode: (value) => decodeSchema('RawResult', value),
    })
    if (
      raw.task_id !== selected.taskId ||
      raw.image_id !== selected.imageId ||
      raw.model_id !== selected.modelId ||
      raw.raw_version !== selected.rawVersion
    )
      return invalidResponse()
    const api = createReviewApi(client, raw)
    const [draft, formal] = await Promise.all([
      optional(api.draft(signal)),
      optional(
        client.request(`${route}/formal`, {
          signal,
          decode(value) {
            const checked = decodeSchema('FormalResult', value)
            documentFromSeed(api.original, checked)
            return checked
          },
        }),
      ),
    ])
    if ((draft?.base_revision_id ?? null) !== (formal?.revision.revision_id ?? null))
      throw new ApiFailure('http', 'revision_conflict', 409)
    if (signal.aborted) throw new ApiFailure('cancelled', 'context_changed')
    return Object.freeze({
      selection: selected,
      caseId,
      original: api.original,
      draft,
      formal,
      api,
      models: Object.freeze([...models]),
    })
  }
  return Object.freeze({
    async load(selection: ReviewSelection, signal: AbortSignal) {
      const selected = checkedSelection(selection)
      const task = await readTask(selected.taskId, signal)
      return readContext(selected, task, signal)
    },
    async forTask(taskId: string, signal: AbortSignal) {
      const task = await readTask(taskId, signal)
      return {
        task,
        load: (selection: ReviewSelection) =>
          readContext(checkedSelection(selection), task, signal),
      }
    },
    image(asset: string, signal: AbortSignal) {
      return client.request(`/assets/${resource(asset)}`, {
        signal,
        response: 'image',
        timeoutMs: 60_000,
        decode: (value) => (value instanceof Blob ? value : invalidResponse()),
      })
    },
  })
}
export type ReviewContextApi = ReturnType<typeof createReviewContextApi>
export type ReviewContext = Awaited<ReturnType<ReviewContextApi['load']>>
