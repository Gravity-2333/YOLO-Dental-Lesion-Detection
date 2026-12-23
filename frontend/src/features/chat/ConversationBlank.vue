<script setup lang="ts">
import { MessageSquarePlus } from '@lucide/vue'
import { ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import { ApiFailure } from '@/shared/api/errors'
import { createChatApi, type ConversationCreate } from './chatApi'
import type { ConversationDetail } from './conversationsApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  detail: ConversationDetail
  writable: boolean
  disabled?: boolean
  generation: number
}>()
const emit = defineEmits<{ lock: [value: boolean]; changed: [value: ConversationDetail] }>()
const api = createChatApi(props.client)
let source = props.detail.conversation_id
const command = useWriteCommand(async (body: ConversationCreate, key, signal) => {
  const result = await api.create(body, key, signal)
  if (result.conversation_id === source) throw new ApiFailure('protocol', 'invalid_response')
  return result
})
const mustRefresh = ref(false)
watch(command.locked, (value) => emit('lock', value), { flush: 'sync' })
watch(
  () => props.generation,
  () => {
    mustRefresh.value = true
  },
  { flush: 'sync' },
)
watch(
  () => props.detail,
  () => {
    if (!command.locked.value) mustRefresh.value = false
  },
)
async function create() {
  if (
    !props.writable ||
    props.disabled ||
    command.locked.value ||
    mustRefresh.value ||
    props.detail.lifecycle_state === 'trashed'
  )
    return
  source = props.detail.conversation_id
  const { task_id, image_id, model_id, target, advice_id } = props.detail
  const result = await command.execute({
    task_id,
    image_id,
    model_id,
    target: { ...target },
    advice_id,
    title: '',
  })
  if (result) emit('changed', result)
}
async function retry() {
  if (!props.writable || props.disabled || !command.uncertain.value) return
  const result = await command.retry()
  if (result) emit('changed', result)
}
</script>
<template>
  <section aria-label="另开同版本空白对话">
    <p>保留当前对话，围绕同一固定结果另开空白对话。所有新对话均保存，不按数量自动删除。</p>
    <button
      class="button"
      type="button"
      :disabled="
        !writable ||
        disabled ||
        command.locked.value ||
        mustRefresh ||
        detail.lifecycle_state === 'trashed'
      "
      @click="create"
    >
      <MessageSquarePlus :size="16" aria-hidden="true" />
      另开同版本空白对话
    </button>
    <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
    <button
      v-if="command.uncertain.value"
      class="button"
      type="button"
      :disabled="!writable || disabled || command.busy.value"
      @click="retry"
    >
      重试原空白对话请求
    </button>
    <p v-if="mustRefresh && !command.uncertain.value">会话已变化，请重新打开对话后操作。</p>
  </section>
</template>
