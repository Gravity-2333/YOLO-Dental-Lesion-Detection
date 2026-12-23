<script setup lang="ts">
import ConversationTitleForm from './ConversationTitleForm.vue'
import { useTitleDraft } from './conversationTitleDrafts'
import { computed, onScopeDispose, ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import { createRequestScope } from '@/shared/api/requestScope'
import { asApiFailure } from '@/shared/api/errors'
import {
  createConversationsApi,
  type ConversationDetail,
  type ConversationRename,
  type ConversationSummary,
} from './conversationsApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  detail: ConversationDetail
  writable: boolean
  generation: number
}>()
const emit = defineEmits<{ lock: [value: boolean]; changed: [value: ConversationDetail] }>()
const api = createConversationsApi(props.client)
let expected: ConversationSummary = { ...props.detail, target: { ...props.detail.target } }
const command = useWriteCommand((body: ConversationRename, key, signal) =>
  api.rename(expected, body, key, signal),
)
const { title, conflict, canSave, keep, discard } = useTitleDraft(() => props.detail)
const mustRead = ref(false),
  checking = ref(false),
  readError = ref('')
const scope = createRequestScope()
const locked = computed(() => command.locked.value || checking.value)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
watch(
  () => props.generation,
  () => {
    mustRead.value = true
  },
  { flush: 'sync' },
)
function accept(result: ConversationDetail | null, source: 'write' | 'read') {
  if (result) {
    if (
      result.conversation_id !== props.detail.conversation_id ||
      result.revision < props.detail.revision
    ) {
      mustRead.value = true
      return
    }
    mustRead.value = false
    command.error.value = null
    if (source === 'write') discard()
    emit('changed', result)
  } else if (!command.uncertain.value) mustRead.value = true
}
async function rename() {
  if (!props.writable || locked.value || mustRead.value || !canSave.value) return
  expected = { ...props.detail, target: { ...props.detail.target } }
  accept(
    await command.execute({ expected_revision: expected.revision, title: title.value }),
    'write',
  )
}
async function retry() {
  if (!props.writable || command.busy.value || !command.uncertain.value) return
  accept(await command.retry(), 'write')
}
async function readBack() {
  if (locked.value) return
  const ticket = scope.begin()
  checking.value = true
  readError.value = ''
  try {
    accept(ticket.accept(await api.detail(props.detail, ticket.signal)), 'read')
  } catch (cause) {
    if (ticket.isCurrent()) readError.value = asApiFailure(cause).message
  } finally {
    if (ticket.isCurrent()) checking.value = false
  }
}
onScopeDispose(() => scope.dispose())
</script>
<template>
  <section aria-label="修改对话标题">
    <ConversationTitleForm
      v-model="title"
      :saved="detail.title"
      :disabled="!writable || locked || mustRead"
      :conflict="conflict"
      :can-save="canSave"
      @save="rename"
      @keep="keep"
      @discard="discard"
    />
    <p v-if="!writable">当前只读，获得编辑权限后可以改名。</p>
    <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
    <template v-if="command.uncertain.value">
      <p role="alert">尚未确认是否已改名。请用刚才填写的标题重试，确认后再切换对话。</p>
      <button
        class="button"
        type="button"
        :disabled="!writable || command.busy.value"
        @click="retry"
      >
        重试原改名请求
      </button>
    </template>
    <p v-if="mustRead">会话或对话状态已变化，请先读取服务器当前标题，再决定是否修改。</p>
    <button
      v-if="mustRead && !command.uncertain.value"
      class="button"
      type="button"
      :disabled="locked"
      @click="readBack"
    >
      读取当前对话
    </button>
    <p v-if="readError" role="alert">{{ readError }}</p>
  </section>
</template>
