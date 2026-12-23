import type { DetectionRequest, ModelCatalog, TaskDetail } from './detectionApi'
export type DetectionOptions = Omit<DetectionRequest, 'patient_id' | 'upload_ids'>
export function defaultDetectionOptions(): DetectionOptions {
  return { model_ids: [], device: 'cpu', conf: 0.25, iou: 0.7, use_clahe: false, auto_save: false }
}
export function taskDetectionOptions(task: TaskDetail): DetectionOptions {
  const parameters = task.parameters
  return {
    ...defaultDetectionOptions(),
    model_ids: [...(task.model_ids ?? [])],
    ...(parameters
      ? {
          device: parameters.device,
          conf: parameters.conf,
          iou: parameters.iou,
          use_clahe: parameters.use_clahe,
          auto_save: parameters.auto_save,
        }
      : {}),
  }
}
export function validDetectionOptions(options: DetectionOptions, catalog: ModelCatalog | null) {
  return (
    options.model_ids.length > 0 &&
    options.model_ids.length <= 2 &&
    new Set(options.model_ids).size === options.model_ids.length &&
    options.model_ids.every((id) =>
      catalog?.items.some((model) => model.model_id === id && model.available),
    ) &&
    Number.isFinite(options.conf) &&
    options.conf >= 0.01 &&
    options.conf <= 0.99 &&
    Number.isFinite(options.iou) &&
    options.iou >= 0.01 &&
    options.iou <= 0.99
  )
}
