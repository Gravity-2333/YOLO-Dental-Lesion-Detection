import { computed, inject, provide, shallowReactive, watch, type InjectionKey } from 'vue'
import type { ConversationSummary, LegacyConversationSummary } from './conversationsApi'

type RecordSummary = ConversationSummary | LegacyConversationSummary
type Draft = { text: string; original: string }
const draftKey: InjectionKey<Map<string, Draft>> = Symbol('conversation title drafts')

function identity(item: RecordSummary) {
  const id = 'record_key' in item ? item.record_key : item.conversation_id
  return JSON.stringify([item.capability, item.patient_id, id])
}

export function provideTitleDrafts() {
  const drafts = shallowReactive(new Map<string, Draft>())
  provide(draftKey, drafts)
  return () => drafts.clear()
}

export function useTitleDraftStatus() {
  const drafts = inject(draftKey, null)
  return (item: RecordSummary) => drafts?.has(identity(item)) ?? false
}

export function useTitleDraft(record: () => RecordSummary) {
  const drafts = inject(draftKey, null) ?? shallowReactive(new Map<string, Draft>())
  const key = computed(() => identity(record()))
  const draft = computed(() => drafts.get(key.value))
  const saved = computed(() => record().title)
  function discard() {
    drafts.delete(key.value)
  }
  const title = computed({
    get: () => draft.value?.text ?? saved.value,
    set(text: string) {
      if (text === saved.value) discard()
      else drafts.set(key.value, { text, original: draft.value?.original ?? saved.value })
    },
  })
  const conflict = computed(() => !!draft.value && draft.value.original !== saved.value)
  const canSave = computed(() => {
    const normalized = title.value.trim().replace(/\s+/gu, ' ')
    // Confirming an automatic title as manual is meaningful for versioned records.
    return (
      !conflict.value &&
      !!normalized &&
      (record().capability !== 'legacy_unbound' || normalized !== saved.value)
    )
  })
  function keep() {
    if (draft.value) drafts.set(key.value, { text: draft.value.text, original: saved.value })
  }
  watch(
    [key, saved],
    () => {
      if (draft.value?.text === saved.value) discard()
    },
    { immediate: true },
  )
  return { title, conflict, canSave, keep, discard }
}
