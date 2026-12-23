import type { components } from './api/generated/schema'

export function partialCaseStatus(item?: components['schemas']['TaskItemState'] | null) {
  const refs = item?.result_refs
  if (!refs?.case_id || !refs.models?.length) return null
  const remainingModels = refs.models
    .filter((model) => !model.revision_id)
    .map((model) => model.model_id)
  const saved = refs.models.length - remainingModels.length
  if (!saved || !remainingModels.length) return null
  return { label: `${saved}/${refs.models.length} 个模型已保存`, remainingModels }
}
