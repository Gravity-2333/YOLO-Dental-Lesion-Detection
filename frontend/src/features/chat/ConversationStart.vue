<script setup lang="ts">
import { ClipboardCheck, MessageSquarePlus } from '@lucide/vue'
import { computed, ref, shallowRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import { createChatApi, type ConversationCreate } from './chatApi'
import type { ConversationDetail } from './conversationsApi'
import ConversationRecordDetails from './ConversationRecordDetails.vue'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  source: Omit<ConversationCreate, 'title'>
  hasDraft: boolean
  writable: boolean
  disabled: boolean
  generation: number
}>()
const emit = defineEmits<{ lock: [value: boolean]; submitReview: [] }>()
const api = createChatApi(props.client),
  command = useWriteCommand(api.create)
const detail = shallowRef<ConversationDetail | null>(null)
const title = ref(''),
  allowSaved = ref(false),
  recordLocked = ref(false)
const locked = computed(() => command.locked.value || recordLocked.value)
const label = computed(() =>
  props.source.target.source === 'reviewed' ? '上次正式结果' : '未经复核的原始结果',
)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
watch(
  () => props.source,
  () => {
    allowSaved.value = false
  },
)
watch(
  () => props.generation,
  () => {
    if (!locked.value) detail.value = null
  },
  { flush: 'sync' },
)
async function create() {
  if (!props.writable || props.disabled || locked.value || (props.hasDraft && !allowSaved.value))
    return
  const result = await command.execute({
    ...props.source,
    target: { ...props.source.target },
    title: title.value,
  })
  if (result) detail.value = result
}
async function retry() {
  if (!props.writable || !command.uncertain.value) return
  const result = await command.retry()
  if (result) detail.value = result
}
</script>
<template>
  <section class="conversation-start" aria-label="围绕结果新建对话">
    <h3>结果对话</h3>
    <template v-if="!detail">
      <p>对话将始终使用{{ label }}，不包含未提交的草稿。消息保存在本工作区。</p>
      <label class="field"
        >对话标题<input v-model="title" maxlength="80" :disabled="disabled || locked"
      /></label>
      <template v-if="hasDraft">
        <button
          class="button"
          :disabled="disabled || locked || !writable"
          @click="emit('submitReview')"
        >
          <ClipboardCheck :size="16" aria-hidden="true" />
          先提交复核
        </button>
        <label
          ><input v-model="allowSaved" type="checkbox" :disabled="disabled || locked" />我选择使用{{
            label
          }}新建对话</label
        >
      </template>
      <button
        class="button"
        :disabled="disabled || locked || !writable || (hasDraft && !allowSaved)"
        @click="create"
      >
        <MessageSquarePlus :size="16" aria-hidden="true" />
        新建此版本对话
      </button>
    </template>
    <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
    <template v-if="command.uncertain.value">
      <p role="alert">尚未确认是否已创建对话。请重试原操作，避免重复创建。</p>
      <button class="button" :disabled="!writable || command.busy.value" @click="retry">
        重试原新建请求
      </button>
    </template>
    <article v-if="detail">
      <ConversationRecordDetails
        :client="client"
        :detail="detail"
        :writable="writable"
        :disabled="disabled || command.locked.value"
        :generation="generation"
        @changed="detail = $event"
        @lock="recordLocked = $event"
        @refresh="detail = null"
      />
      <p>离开页面后，回复会继续生成。可在“病例档案”的“结果对话记录”中查看。</p>
      <button class="button" :disabled="locked" @click="detail = null">
        保留此对话，返回新建入口
      </button>
    </article>
  </section>
</template>
<style scoped>
.conversation-start {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
}

.conversation-start h3 {
  font-size: 16px;
}

.field {
  max-width: 32rem;
}

.conversation-start > .button {
  justify-self: start;
}
</style>
