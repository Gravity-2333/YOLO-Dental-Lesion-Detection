<script setup lang="ts">
import ConversationTitleForm from './ConversationTitleForm.vue'
import { useTitleDraft } from './conversationTitleDrafts'
import { computed, ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import {
  createConversationsApi,
  type LegacyConversationDetail,
  type LegacyConversationSummary,
  type LegacyConversationRename,
} from './conversationsApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  detail: LegacyConversationDetail
  writable: boolean
  disabled?: boolean
  generation: number
}>()
const emit = defineEmits<{
  lock: [value: boolean]
  changed: [value: LegacyConversationDetail]
  refresh: []
}>()
const api = createConversationsApi(props.client)
let expected: LegacyConversationSummary = { ...props.detail }
const command = useWriteCommand((body: LegacyConversationRename, key, signal) =>
  api.legacyRename(expected, body, key, signal),
)
const { title, conflict, canSave, keep, discard } = useTitleDraft(() => props.detail)
const mustRefresh = ref(false)
const locked = computed(() => command.locked.value)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
watch(
  () => props.generation,
  () => {
    mustRefresh.value = true
  },
  { flush: 'sync' },
)
function accept(value: LegacyConversationDetail | null) {
  if (value) {
    discard()
    mustRefresh.value = false
    emit('changed', value)
  } else if (!command.uncertain.value) mustRefresh.value = true
}
async function rename() {
  if (!props.writable || props.disabled || locked.value || mustRefresh.value || !canSave.value)
    return
  expected = { ...props.detail }
  accept(await command.execute({ title: title.value }))
}
async function retry() {
  if (!props.writable || props.disabled || command.busy.value || !command.uncertain.value) return
  accept(await command.retry())
}
</script>
<template>
  <section aria-label="修改旧对话标题">
    <ConversationTitleForm
      v-model="title"
      legacy
      :saved="detail.title"
      :disabled="!writable || !!disabled || locked || mustRefresh"
      :conflict="conflict"
      :can-save="canSave"
      @save="rename"
      @keep="keep"
      @discard="discard"
    />
    <p v-if="!writable">当前只读，获得编辑权限后可以改名。</p>
    <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
    <template v-if="command.uncertain.value">
      <p role="alert">旧对话改名结果尚未确认。重试会沿用刚才填写的标题，确认后再切换对话。</p>
      <button
        class="button"
        type="button"
        :disabled="!writable || disabled || command.busy.value"
        @click="retry"
      >
        重试原旧对话改名
      </button>
    </template>
    <template v-else-if="mustRefresh">
      <p>会话或旧记录已变化，请刷新列表并重新选择记录后再修改。</p>
      <button class="button" type="button" :disabled="locked || disabled" @click="emit('refresh')">
        刷新旧列表并重新选择
      </button>
    </template>
  </section>
</template>
