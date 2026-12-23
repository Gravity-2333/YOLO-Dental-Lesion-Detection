import type { ReportRequest } from './reportsApi'

export type BatchCandidate = {
  imageId: string
  modelId: string
  rawVersion: string
  ordinal: number
  formalRevision: string | null
  hasDraft: boolean
}
export type BatchChoice = BatchCandidate & {
  enabled: boolean
  useFormal: boolean
  versionChanged: boolean
  adviceId: string | null
  source: Omit<ReportRequest, 'format' | 'advice_id'>
}
export type BatchPreference = Omit<BatchChoice, 'ordinal' | 'hasDraft' | 'adviceId' | 'source'>
export function batchTarget(row: BatchCandidate, useFormal: boolean): ReportRequest['target'] {
  return useFormal && row.formalRevision
    ? { source: 'reviewed', revision_id: row.formalRevision }
    : { source: 'raw', raw_version: row.rawVersion }
}
function identity(row: Pick<BatchCandidate, 'imageId' | 'modelId'>) {
  return `${row.imageId}/${row.modelId}`
}
export function reconcileChoices(
  taskId: string,
  candidates: BatchCandidate[],
  previous: (BatchPreference | BatchChoice)[] | null,
) {
  const prior = new Map(previous?.map((row) => [identity(row), row]))
  const rows = candidates.map((row): BatchChoice => {
    const old = prior.get(identity(row))
    // After submitting a draft, even a previously selected raw result needs a new
    // decision. Offer the new revision without silently including either version.
    const reviewed = old?.enabled && !('source' in old) && old.formalRevision !== row.formalRevision
    const useFormal = row.formalRevision !== null && (reviewed || (old?.useFormal ?? true))
    const sameTarget =
      old &&
      !reviewed &&
      old.rawVersion === row.rawVersion &&
      old.useFormal === useFormal &&
      (!useFormal || old.formalRevision === row.formalRevision)
    // Publishing a formal revision also marks advice on the original result as stale.
    const keepAdvice = sameTarget && 'source' in old && old.formalRevision === row.formalRevision
    return {
      ...row,
      useFormal,
      enabled: previous === null || Boolean(sameTarget && old.enabled),
      versionChanged: Boolean(old?.versionChanged || (old?.enabled && !sameTarget)),
      adviceId: keepAdvice ? old.adviceId : null,
      source: keepAdvice
        ? old.source
        : {
            task_id: taskId,
            image_id: row.imageId,
            model_id: row.modelId,
            target: batchTarget(row, useFormal),
          },
    }
  })
  const available = new Set(rows.map(identity))
  return {
    rows,
    missingSelection:
      previous?.some((row) => row.enabled && !available.has(identity(row))) ?? false,
  }
}
