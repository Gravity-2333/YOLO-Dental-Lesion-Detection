import { computed, inject, provide, ref, shallowReactive, type InjectionKey } from 'vue'

const key: InjectionKey<Map<string, string>> = Symbol('conversation question drafts')

export function provideQuestionDrafts() {
  const drafts = shallowReactive(new Map<string, string>())
  provide(key, drafts)
  return () => drafts.clear()
}

export function useQuestionDraft(conversationId: string) {
  const drafts = inject(key, null)
  if (!drafts) return ref('')
  return computed({
    get: () => drafts.get(conversationId) ?? '',
    set: (text: string) => {
      if (text) drafts.set(conversationId, text)
      else drafts.delete(conversationId)
    },
  })
}
