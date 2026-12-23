import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { ApiFailure } from '@/shared/api/errors'
import { invalidResponse } from '@/shared/api/validation'
import { createReviewContextApi } from './reviewContextApi'
import { contentKey, documentFromSeed } from './reviewDocument'

export type BatchExportOption = {
  imageId: string
  modelId: string
  rawVersion: string
  ordinal: number
  formalRevision: string | null
  hasDraft: boolean
}

/** Read explicit versions and compare draft contents using the editor's own rules. */
export function createBatchExportOptions(client: Pick<ApiClient, 'request'>) {
  const api = createReviewContextApi(client)
  return async (
    task: components['schemas']['TaskDetail'],
    signal: AbortSignal,
    onProgress?: (completed: number) => void,
  ) => {
    if (['queued', 'running'].includes(task.status))
      throw new ApiFailure('client', 'batch_detection_in_progress')
    if (!task.items.length || task.items.length > 50) return invalidResponse()
    const batch = await api.forTask(task.task_id, signal)
    if (
      batch.task.task_id !== task.task_id ||
      batch.task.patient_id !== task.patient_id ||
      batch.task.status !== task.status ||
      batch.task.items.length !== task.items.length
    )
      return invalidResponse()
    const results: BatchExportOption[] = []
    const identities = new Set<string>()
    // Sequential reads keep the maximum 100 result contexts from flooding the host.
    // Abort and discard the complete selection on any failure; never omit a failed read.
    for (const item of task.items) {
      for (const model of item.result_refs?.models ?? []) {
        if (!item.image_id || signal.aborted) throw new ApiFailure('cancelled', 'context_changed')
        const identity = `${item.image_id}/${model.model_id}`
        if (identities.has(identity) || identities.size >= 100) return invalidResponse()
        identities.add(identity)
        const context = await batch.load({
          patientId: task.patient_id,
          taskId: task.task_id,
          imageId: item.image_id,
          modelId: model.model_id,
          rawVersion: model.raw_version,
        })
        const base = documentFromSeed(context.original, context.formal ?? undefined)
        const draft = context.draft ? documentFromSeed(context.original, context.draft) : base
        results.push({
          imageId: item.image_id,
          modelId: model.model_id,
          rawVersion: model.raw_version,
          ordinal: item.ordinal,
          formalRevision: context.formal?.revision.revision_id ?? null,
          hasDraft: contentKey(draft) !== contentKey(base),
        })
        onProgress?.(results.length)
      }
    }
    if (signal.aborted) throw new ApiFailure('cancelled', 'context_changed')
    return results
  }
}
