<script setup lang="ts">
import { RefreshCw, RotateCcw, Square } from '@lucide/vue'
import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import { createRequestScope } from '@/shared/api/requestScope'
import { asApiFailure, readFailureMessage } from '@/shared/api/errors'
import { createConversationsApi, type ConversationDetail } from './conversationsApi'
import { createChatApi, type ChatSend } from './chatApi'
import ConversationRewrite from './ConversationRewrite.vue'
import ConversationHistory from './ConversationHistory.vue'
import ConversationQuestionForm from './ConversationQuestionForm.vue'
import { useQuestionDraft } from './questionDrafts'

const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  detail: ConversationDetail
  writable: boolean
  generation: number
  disabled?: boolean
}>()
const emit = defineEmits<{ changed: [value: ConversationDetail]; lock: [value: boolean] }>()
const api = createChatApi(props.client),
  conversations = createConversationsApi(props.client)
const conversation = props.detail.conversation_id
const command = useWriteCommand(async (body: ChatSend, key, signal) => {
  await api.send(conversation, body, key, signal)
  return body
})
const cancellation = useWriteCommand((id: string, _key, signal) =>
  api.cancel(conversation, id, signal),
)
const scope = createRequestScope()
const message = useQuestionDraft(conversation)
const pendingSend = shallowRef<{ text: string; fromDraft: boolean } | null>(null)
const error = ref(''),
  checking = ref(false),
  mustRead = ref(false)
const active = computed(
  () =>
    !!props.detail.generation &&
    ['queued', 'running', 'cancelling'].includes(props.detail.generation.status),
)
const rewriteLocked = ref(false)
const locked = computed(
  () => command.locked.value || cancellation.locked.value || rewriteLocked.value,
)
const blocked = computed(
  () => !props.writable || props.disabled || locked.value || checking.value || mustRead.value,
)
const latestMetadata = computed(() => {
  const last = props.detail.messages.at(-1)
  return last?.role === 'assistant' ? last.metadata : null
})
const followups = computed(() => latestMetadata.value?.followups?.slice(0, 3) ?? [])
const retryable = computed(
  () =>
    !!props.detail.generation &&
    ['failed', 'cancelled', 'interrupted'].includes(props.detail.generation.status),
)
const status = computed(() =>
  props.detail.generation
    ? {
        queued: '已受理，等待生成',
        running: '正在生成',
        cancelling: '已请求取消，等待当前请求结束',
        succeeded: '回复已保存',
        failed: '生成失败，可检查主机 AI 设置后重试',
        cancelled: '已取消，未保存新回复',
        interrupted: '上次生成已中断，不会自动重发',
      }[props.detail.generation.status]
    : '',
)
let timer: ReturnType<typeof setTimeout> | undefined
let disposed = false
function stopPolling() {
  if (timer) clearTimeout(timer)
  timer = undefined
}
function schedule() {
  stopPolling()
  if (!disposed && active.value && !mustRead.value && !locked.value)
    timer = setTimeout(() => void refresh(), 1200)
}
async function refresh() {
  if (disposed || checking.value || locked.value) return
  const ticket = scope.begin()
  checking.value = true
  error.value = ''
  try {
    const result = ticket.accept(await conversations.detail(props.detail, ticket.signal))
    if (result.revision < props.detail.revision) return
    mustRead.value = false
    command.error.value = null
    cancellation.error.value = null
    emit('changed', result)
  } catch (cause) {
    if (ticket.isCurrent()) {
      error.value = readFailureMessage(asApiFailure(cause))
      mustRead.value = true
    }
  } finally {
    if (ticket.isCurrent()) {
      checking.value = false
      schedule()
    }
  }
}
async function send(text: string, source: 'draft' | 'followup' | 'retry') {
  if (blocked.value || active.value || !text.trim()) return
  if (
    source === 'followup' &&
    (latestMetadata.value?.followup_action !== 'send' || !followups.value.includes(text))
  )
    return
  if (source === 'retry' && (!retryable.value || props.detail.messages.at(-1)?.role !== 'user'))
    return
  stopPolling()
  pendingSend.value = { text, fromDraft: source === 'draft' }
  const sent = await command.execute({
    expected_revision: props.detail.revision,
    message: text,
    retry_generation_id: source === 'retry' ? props.detail.generation?.generation_id : null,
  })
  await finishSend(sent)
}
async function retryRequest() {
  if (!props.writable || !command.uncertain.value) return
  await finishSend(await command.retry())
}
async function finishSend(sent: ChatSend | null) {
  if (sent) {
    if (pendingSend.value?.fromDraft && message.value === sent.message) message.value = ''
    pendingSend.value = null
    await refresh()
  } else if (!command.uncertain.value) {
    pendingSend.value = null
    mustRead.value = true
  }
}
async function cancel() {
  if (blocked.value || !active.value || !props.detail.generation) return
  stopPolling()
  if (await cancellation.execute(props.detail.generation.generation_id)) await refresh()
  else if (!cancellation.uncertain.value) mustRead.value = true
}
async function retryCancel() {
  if (!props.writable || !cancellation.uncertain.value) return
  if (await cancellation.retry()) await refresh()
  else if (!cancellation.uncertain.value) mustRead.value = true
}
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
watch(() => props.detail.generation?.status, schedule, { immediate: true })
watch(
  () => props.generation,
  () => {
    scope.dispose()
    checking.value = false
    mustRead.value = true
    stopPolling()
  },
  { flush: 'sync' },
)
onScopeDispose(() => {
  disposed = true
  stopPolling()
  scope.dispose()
})
</script>
<template>
  <section class="conversation-composer" aria-label="发送提问">
    <p>
      向主机配置的 AI
      服务发送本对话的检测文字、对话消息及提示词，不发送影像、患者编号或文件路径。请勿在消息中填写不必要的个人信息。
    </p>
    <p v-if="detail.stale">本对话仍使用旧版结果。要讨论最新结果，请返回复核页新建对话。</p>
    <p v-if="status" role="status">{{ status }}</p>
    <p v-for="warning in latestMetadata?.automation_warnings ?? []" :key="warning" role="status">
      {{
        warning === 'title_failed'
          ? 'AI 标题生成失败，已使用本地标题。回复已保存。'
          : '未能生成推荐追问。回复已保存。'
      }}
    </p>
    <ConversationQuestionForm
      v-model="message"
      :disabled="!!blocked || active"
      :followups="followups"
      :direct="latestMetadata?.followup_action === 'send'"
      @send="send(message, 'draft')"
      @followup="send($event, 'followup')"
    />
    <button
      v-if="retryable"
      class="button"
      :disabled="blocked"
      @click="send(detail.messages.at(-1)?.content ?? '', 'retry')"
    >
      <RotateCcw :size="16" aria-hidden="true" />
      重新生成上次失败的提问
    </button>
    <button
      v-if="active"
      class="button"
      :disabled="blocked || detail.generation?.status === 'cancelling'"
      @click="cancel"
    >
      <Square :size="16" aria-hidden="true" />
      取消本次生成
    </button>
    <button class="button" :disabled="locked || checking" @click="refresh">
      <RefreshCw :size="16" aria-hidden="true" />
      刷新对话与生成状态
    </button>
    <p v-if="mustRead">会话或服务器状态已变化，请先刷新。</p>
    <p v-if="command.error.value || cancellation.error.value || error" role="alert">
      {{ error || command.error.value?.message || cancellation.error.value?.message }}
    </p>
    <template v-if="command.uncertain.value">
      <p role="alert">发送结果未知。请核对并重试刚才的提问，确认后再切换对话或发送新问题。</p>
      <details v-if="pendingSend">
        <summary>核对待确认的提问</summary>
        <p class="pending-question">{{ pendingSend.text }}</p>
      </details>
      <button class="button" :disabled="!writable || command.busy.value" @click="retryRequest">
        重试原发送请求
      </button>
    </template>
    <template v-if="cancellation.uncertain.value">
      <p role="alert">取消结果未知，请核对原生成请求。</p>
      <button class="button" :disabled="!writable || cancellation.busy.value" @click="retryCancel">
        重试原取消请求
      </button>
    </template>
    <ConversationRewrite
      :client="client"
      :detail="detail"
      :writable="writable"
      :generation="generation"
      :disabled="
        disabled || checking || mustRead || command.locked.value || cancellation.locked.value
      "
      @lock="rewriteLocked = $event"
      @refresh="refresh"
    />
    <ConversationHistory :client="client" :detail="detail" :generation="generation" />
  </section>
</template>
<style>
.conversation-composer {
  min-width: 0;
}

.conversation-composer textarea {
  width: 100%;
  min-width: 0;
  padding: var(--space-2) var(--space-3);
  resize: vertical;
  font-size: 1rem;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text-primary);
}

.conversation-composer .pending-question {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
