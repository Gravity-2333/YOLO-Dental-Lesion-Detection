import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'

export type DetectionPreferences = components['schemas']['DetectionPreferences']
export type ViewingPreferences = components['schemas']['ViewingPreferences']
export type ChatPreferences = components['schemas']['ChatPreferences']
export type AdvicePreferences = components['schemas']['AdvicePreferences']
export type SettingsDetail = components['schemas']['SettingsDetail']
export type SettingsUpdate = components['schemas']['SettingsUpdate']
export type SettingsValues = Pick<SettingsDetail, 'detection' | 'viewing' | 'advice' | 'chat'>
export function preferencesKey(value: DetectionPreferences) {
  return JSON.stringify([
    value.model_ids,
    value.device,
    value.conf,
    value.iou,
    value.use_clahe,
    value.auto_save,
  ])
}
export function copyPreferences(value: DetectionPreferences): DetectionPreferences {
  return {
    model_ids: [...value.model_ids],
    device: value.device,
    conf: value.conf,
    iou: value.iou,
    use_clahe: value.use_clahe,
    auto_save: value.auto_save,
  }
}
export function copyViewing(value: ViewingPreferences): ViewingPreferences {
  return {
    enable_compare: value.enable_compare,
    magnifier_enabled: value.magnifier_enabled,
    show_summary: value.show_summary,
  }
}
export function copyAdvice(value: AdvicePreferences): AdvicePreferences {
  return { advice_style: value.advice_style, custom_prompt: value.custom_prompt }
}
export function copyChat(value: ChatPreferences): ChatPreferences {
  return {
    title_generation_mode: value.title_generation_mode,
    title_generation_prompt: value.title_generation_prompt,
    followup_generation_enabled: value.followup_generation_enabled,
    followup_generation_prompt: value.followup_generation_prompt,
    followup_click_action: value.followup_click_action,
    task_temperature: value.task_temperature,
    task_max_tokens: value.task_max_tokens,
  }
}
export function copySettings(value: SettingsValues): SettingsValues {
  return {
    detection: copyPreferences(value.detection),
    viewing: copyViewing(value.viewing),
    advice: copyAdvice(value.advice),
    chat: copyChat(value.chat),
  }
}
function keepEditedFields<T extends object>(base: T, edited: T, latest: T): T {
  const result = { ...latest }
  for (const field of Object.keys(base) as (keyof T)[]) {
    if (JSON.stringify(base[field]) !== JSON.stringify(edited[field])) result[field] = edited[field]
  }
  return result
}
export function reapplySettings(
  base: SettingsValues,
  edited: SettingsValues,
  latest: SettingsValues,
) {
  return copySettings({
    detection: keepEditedFields(base.detection, edited.detection, latest.detection),
    viewing: keepEditedFields(base.viewing, edited.viewing, latest.viewing),
    advice: keepEditedFields(base.advice, edited.advice, latest.advice),
    chat: keepEditedFields(base.chat, edited.chat, latest.chat),
  })
}
export function settingsValidationHint({ detection, viewing, advice, chat }: SettingsValues) {
  const count = detection.model_ids.length
  if (!count || count > 2) return '请选择一至两个模型。'
  if (!viewing.enable_compare && count > 1) return '对比已关闭，请只保留一个模型。'
  const inRange = (n: number, min: number, max: number) =>
    Number.isFinite(n) && n >= min && n <= max
  if (!inRange(detection.conf, 0.01, 0.99)) return '置信度阈值须在 0.01 至 0.99 之间。'
  if (!inRange(detection.iou, 0.01, 0.99)) return 'IoU 阈值须在 0.01 至 0.99 之间。'
  if (!inRange(chat.task_temperature, 0, 2)) return '标题／追问生成温度须在 0 至 2 之间。'
  if (!Number.isInteger(chat.task_max_tokens) || !inRange(chat.task_max_tokens, 32, 800))
    return '标题／追问输出 Token 上限须为 32 至 800 的整数。'
  if (
    [advice.custom_prompt, chat.title_generation_prompt, chat.followup_generation_prompt].some(
      (prompt) => prompt.length > 100000,
    )
  )
    return '每项提示词最多可输入 100000 个字符。'
  return ''
}
export function settingsKey(value: SettingsValues) {
  return JSON.stringify([
    preferencesKey(value.detection),
    value.viewing.magnifier_enabled,
    value.viewing.show_summary,
    value.viewing.enable_compare,
    value.advice.advice_style,
    value.advice.custom_prompt,
    copyChat(value.chat),
  ])
}
export function createSettingsApi(client: Pick<ApiClient, 'request'>) {
  return {
    detail(signal?: AbortSignal) {
      return client.request('/settings', {
        signal,
        decode: (value) => decodeSchema('SettingsDetail', value),
      })
    },
    update(body: SettingsUpdate, key: string, signal?: AbortSignal) {
      return client.request('/settings', {
        method: 'PUT',
        protection: 'lease',
        body,
        idempotencyKey: key,
        signal,
        decode(value) {
          const result = decodeSchema('SettingsDetail', value)
          if (result.revision < body.expected_revision || settingsKey(result) !== settingsKey(body))
            return invalidResponse()
          return result
        },
      })
    },
  }
}
