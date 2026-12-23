<script setup lang="ts">
import { onScopeDispose, ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { createRequestScope } from '@/shared/api/requestScope'
import { asApiFailure, readFailureMessage } from '@/shared/api/errors'
import type { ConversationDetail } from './conversationsApi'
import { createChatApi, type MessageHistory } from './chatApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  detail: ConversationDetail
  generation: number
}>()
const api = createChatApi(props.client),
  scope = createRequestScope()
const history = ref<MessageHistory>(),
  selectedRevision = ref<number | null>(null),
  error = ref(''),
  loading = ref(false)
async function open(revision: number) {
  if (!props.detail.message_history?.some((item) => item.revision === revision)) return
  const ticket = scope.begin()
  selectedRevision.value = revision
  loading.value = true
  error.value = ''
  history.value = undefined
  try {
    history.value = ticket.accept(
      await api.history(props.detail.conversation_id, revision, ticket.signal),
    )
  } catch (cause) {
    if (ticket.isCurrent()) error.value = readFailureMessage(asApiFailure(cause))
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
function clear() {
  scope.dispose()
  selectedRevision.value = null
  history.value = undefined
  error.value = ''
  loading.value = false
}
watch([() => props.detail.conversation_id, () => props.generation], clear, { flush: 'sync' })
watch(
  () => props.detail.message_history,
  (revisions) => {
    if (
      selectedRevision.value !== null &&
      !revisions?.some((item) => item.revision === selectedRevision.value)
    )
      clear()
  },
  { flush: 'sync' },
)
onScopeDispose(() => scope.dispose())
</script>
<template>
  <details>
    <summary>消息历史（{{ detail.message_history?.length ?? 0 }}）</summary>
    <p>只读查看替换前的消息；不会恢复旧消息或再次请求 AI。</p>
    <button
      v-for="item in detail.message_history ?? []"
      :key="item.revision"
      class="button"
      :disabled="loading"
      @click="open(item.revision)"
    >
      修订 {{ item.revision }} · {{ item.reason === 'edit' ? '编辑前' : '重新生成前' }} ·
      {{ item.message_count }} 条消息
    </button>
    <p v-if="loading" role="status">正在读取历史消息</p>
    <div v-if="error && selectedRevision !== null" class="button-row">
      <p role="alert">读取修订 {{ selectedRevision }} 的消息失败。{{ error }}</p>
      <button class="button" type="button" @click="open(selectedRevision)">重试读取历史消息</button>
    </div>
    <section v-if="history" :aria-label="`消息历史修订 ${history.revision}`">
      <p>
        修订 {{ history.revision }} · 保存于
        <time :datetime="history.archived_at">{{
          new Date(history.archived_at).toLocaleString()
        }}</time>
      </p>
      <ol>
        <li v-for="(message, index) in history.messages" :key="index">
          <strong>{{
            message.role === 'user'
              ? '我的提问'
              : message.role === 'assistant'
                ? '助手回复'
                : '上下文说明'
          }}</strong>
          <p class="history-text">{{ message.content }}</p>
        </li>
      </ol>
    </section>
  </details>
</template>
<style scoped>
.history-text {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
