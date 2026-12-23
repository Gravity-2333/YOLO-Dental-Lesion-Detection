<script setup lang="ts">
import { PencilLine, RotateCcw } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import type { ConversationDetail } from './conversationsApi'
import { createChatApi, type RewriteRequest } from './chatApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  detail: ConversationDetail
  writable: boolean
  disabled?: boolean
  generation: number
}>()
const emit = defineEmits<{ lock: [value: boolean]; refresh: [] }>()
const api = createChatApi(props.client)
const conversation = props.detail.conversation_id
const command = useWriteCommand((body: RewriteRequest, key, signal) =>
  api.rewrite(conversation, body, key, signal),
)
const selected = ref(-1),
  text = ref(''),
  confirmed = ref(false),
  mustRead = ref(false)
const questions = computed(() =>
  props.detail.messages
    .map((message, index) => ({ ...message, index }))
    .filter((message) => message.role === 'user'),
)
const blocked = computed(
  () =>
    !props.writable ||
    props.disabled ||
    command.locked.value ||
    mustRead.value ||
    ['queued', 'running', 'cancelling'].includes(props.detail.generation?.status ?? ''),
)
function reset() {
  selected.value = questions.value.at(-1)?.index ?? -1
  text.value = props.detail.messages[selected.value]?.content ?? ''
  confirmed.value = false
}
watch(
  () => props.detail,
  (value, previous) => {
    if (!command.locked.value) {
      mustRead.value = false
      const messagesChanged =
        !previous ||
        value.conversation_id !== previous.conversation_id ||
        value.messages.length !== previous.messages.length ||
        value.messages.some(
          (message, index) =>
            message.role !== previous.messages[index]?.role ||
            message.content !== previous.messages[index]?.content,
        )
      if (messagesChanged) reset()
      else if (value.revision !== previous.revision) confirmed.value = false
    }
  },
  { immediate: true },
)
watch(selected, () => {
  text.value = props.detail.messages[selected.value]?.content ?? ''
  confirmed.value = false
})
watch(
  () => props.generation,
  () => {
    mustRead.value = true
    confirmed.value = false
  },
  { flush: 'sync' },
)
watch(command.locked, (value) => emit('lock', value), { flush: 'sync' })
async function submit(operation: RewriteRequest['operation']) {
  if (
    blocked.value ||
    !confirmed.value ||
    selected.value < 0 ||
    (operation === 'edit' && !text.value.trim())
  )
    return
  const result = await command.execute({
    expected_revision: props.detail.revision,
    message_index: selected.value,
    operation,
    message: operation === 'edit' ? text.value : null,
  })
  mustRead.value = true
  if (result) {
    confirmed.value = false
    emit('refresh')
  }
}
async function retry() {
  if (!props.writable || !command.uncertain.value) return
  const result = await command.retry()
  mustRead.value = true
  if (result) {
    confirmed.value = false
    emit('refresh')
  }
}
</script>
<template>
  <section class="rewrite-panel" aria-label="编辑提问与重新生成">
    <label class="field"
      >选择提问<select v-model.number="selected" :disabled="blocked || !questions.length">
        <option v-for="question in questions" :key="question.index" :value="question.index">
          第 {{ question.index + 1 }} 条 · {{ question.content.slice(0, 60) }}
        </option>
      </select></label
    >
    <label class="field"
      >编辑提问<textarea
        v-model="text"
        rows="3"
        maxlength="20000"
        :disabled="blocked || selected < 0"
      />
    </label>
    <p>
      从所选提问重新生成，会替换它后面的消息。替换前的完整消息保留在“消息历史”中；检测结果版本不变。
    </p>
    <label
      ><input
        v-model="confirmed"
        type="checkbox"
        :disabled="blocked || selected < 0"
      />我确认替换后续消息并请求 AI 生成新回复</label
    >
    <div class="button-row">
      <button
        class="button"
        :disabled="blocked || !confirmed || !text.trim()"
        @click="submit('edit')"
      >
        <PencilLine :size="16" aria-hidden="true" />
        保存编辑并生成
      </button>
      <button class="button" :disabled="blocked || !confirmed" @click="submit('regenerate')">
        <RotateCcw :size="16" aria-hidden="true" />
        按原提问重新生成
      </button>
    </div>
    <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
    <template v-if="command.uncertain.value">
      <p role="alert">
        暂时无法确认是否已开始生成。请重试原操作，消息不会重复替换，回复也不会重复生成。
      </p>
      <button class="button" :disabled="!writable || command.busy.value" @click="retry">
        重试原编辑或生成请求
      </button>
    </template>
    <p v-else-if="mustRead">请刷新对话与生成状态后继续。</p>
  </section>
</template>
<style scoped>
.rewrite-panel {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-2);
  margin-block: var(--space-3);
}
</style>
