import { inject, provide, type InjectionKey } from 'vue'
import type { BatchChoice, BatchPreference } from './batchReportChoices'
import type { BatchReportRequest } from './reportsApi'

type SelectionDraft = {
  rows: BatchPreference[]
  format: BatchReportRequest['format']
  fromReview: boolean
}
const key: InjectionKey<Map<string, SelectionDraft>> = Symbol('batch export selections')

// The signed-in shell owns these choices. Never put them in storage or router history.
export function provideBatchSelections() {
  provide(key, new Map())
}

export function useBatchSelection(taskId: string) {
  const drafts = inject(key, null)
  const saved = drafts?.get(taskId)
  function clear() {
    drafts?.delete(taskId)
  }
  function remember(rows: BatchChoice[], format: SelectionDraft['format'], fromReview: boolean) {
    drafts?.set(taskId, {
      format,
      fromReview,
      rows: rows.map(
        ({ imageId, modelId, rawVersion, formalRevision, enabled, useFormal, versionChanged }) => ({
          imageId,
          modelId,
          rawVersion,
          formalRevision,
          enabled,
          useFormal,
          versionChanged,
        }),
      ),
    })
  }
  return { saved, remember, clear }
}
