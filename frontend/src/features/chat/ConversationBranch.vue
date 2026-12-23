<script setup lang="ts">
import { GitBranch } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import type { ConversationDetail, ConversationSummary } from './conversationsApi'
import { createChatApi, type BranchRequest } from './chatApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  detail: ConversationDetail
  writable: boolean
  disabled?: boolean
  generation: number
}>()
const emit = defineEmits<{ lock: [value: boolean]; changed: [value: ConversationDetail] }>()
const api = createChatApi(props.client)
let expected: ConversationSummary = { ...props.detail, target: { ...props.detail.target } }
const command = useWriteCommand((body: BranchRequest, key, signal) =>
  api.branch(expected, body, key, signal),
)
const selected = ref(0),
  mustRead = ref(false)
const active = computed(() =>
  ['queued', 'running', 'cancelling'].includes(props.detail.generation?.status ?? ''),
)
const disabled = computed(
  () => !props.writable || props.disabled || active.value || command.locked.value || mustRead.value,
)
watch(command.locked, (value) => emit('lock', value), { flush: 'sync' })
watch(
  () => props.generation,
  () => {
    mustRead.value = true
  },
  { flush: 'sync' },
)
watch(
  () => props.detail,
  (current, previous) => {
    if (!command.locked.value) mustRead.value = false
    if (current.conversation_id !== previous.conversation_id) selected.value = 0
    else if (
      previous.messages
        .slice(0, selected.value + 1)
        .some(
          (message, index) =>
            message.role !== current.messages[index]?.role ||
            message.content !== current.messages[index]?.content,
        )
    )
      selected.value = -1
  },
)
async function create() {
  if (disabled.value || !props.detail.messages[selected.value]) return
  expected = { ...props.detail, target: { ...props.detail.target } }
  const result = await command.execute({
    expected_revision: expected.revision,
    message_index: selected.value,
  })
  if (result) emit('changed', result)
  else if (!command.uncertain.value) mustRead.value = true
}
async function retry() {
  if (!props.writable || !command.uncertain.value) return
  const result = await command.retry()
  if (result) emit('changed', result)
  else if (!command.uncertain.value) mustRead.value = true
}
</script>
<template>
  <section aria-label="从消息创建对话分支">
    <p v-if="detail.branch_origin">
      来源对话 {{ detail.branch_origin.conversation_id }} · 修订
      {{ detail.branch_origin.revision }} · 第 {{ detail.branch_origin.message_index + 1 }} 条消息。
    </p>
    <p>复制所选消息及之前的内容到新对话，保留原对话和固定结果版本；此操作不调用 AI。</p>
    <label class="branch-choice field"
      >分支截至消息<select
        v-model.number="selected"
        :disabled="disabled || !detail.messages.length"
      >
        <option v-if="selected < 0" disabled :value="-1">请重新选择截止消息</option>
        <option v-for="(message, index) in detail.messages" :key="index" :value="index">
          {{ index + 1 }} ·
          {{
            message.role === 'user'
              ? '我的提问'
              : message.role === 'assistant'
                ? '助手回复'
                : '上下文说明'
          }}
          · {{ message.content.slice(0, 40) }}
        </option>
      </select></label
    >
    <p v-if="selected < 0" role="status">原来选中的消息或之前的内容已有变化，请重新选择。</p>
    <p v-else-if="detail.messages.length" class="muted">
      新分支将包含前 {{ selected + 1 }} 条消息。
    </p>
    <button class="button" :disabled="disabled || !detail.messages[selected]" @click="create">
      <GitBranch :size="16" aria-hidden="true" />
      创建并打开分支
    </button>
    <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
    <template v-if="command.uncertain.value">
      <p role="alert">分支是否创建尚未确认，请重试原请求，不能重复创建或切换。</p>
      <button class="button" :disabled="!writable || command.busy.value" @click="retry">
        重试原分支请求
      </button>
    </template>
    <p v-if="mustRead && !command.uncertain.value">
      请先使用“刷新对话与生成状态”读取当前修订，再创建分支。
    </p>
  </section>
</template>
<style scoped>
.branch-choice {
  min-width: 0;
  margin-block: var(--space-2);
}
</style>
