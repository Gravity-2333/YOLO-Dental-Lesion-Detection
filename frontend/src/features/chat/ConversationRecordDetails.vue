<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import type { ConversationDetail, AnyConversationDetail } from './conversationsApi'
import ConversationRename from './ConversationRename.vue'
import ConversationComposer from './ConversationComposer.vue'
import ConversationBranch from './ConversationBranch.vue'
import ConversationExport from './ConversationExport.vue'
import ConversationLifecycleActions from './ConversationLifecycleActions.vue'
import ConversationBlank from './ConversationBlank.vue'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  detail: ConversationDetail
  writable: boolean
  disabled?: boolean
  generation: number
}>()
const emit = defineEmits<{
  lock: [value: boolean]
  changed: [value: ConversationDetail]
  refresh: []
}>()
const titleLocked = ref(false),
  chatLocked = ref(false),
  branchLocked = ref(false),
  lifecycleLocked = ref(false),
  blankLocked = ref(false)
const ownLocked = computed(
  () =>
    titleLocked.value ||
    chatLocked.value ||
    branchLocked.value ||
    lifecycleLocked.value ||
    blankLocked.value,
)
watch(ownLocked, (value) => emit('lock', value), { flush: 'sync' })
const canEdit = computed(() => props.writable && props.detail.lifecycle_state !== 'trashed')
const active = computed(() =>
  ['queued', 'running', 'cancelling'].includes(props.detail.generation?.status ?? ''),
)
function changed(value: AnyConversationDetail) {
  if (value.capability === 'version_context') emit('changed', value)
}
</script>
<template>
  <article class="conversation-record" aria-label="对话详情">
    <h3>{{ detail.title || '未命名对话' }}</h3>
    <p>
      患者：{{ detail.patient_id }}；模型：{{ detail.model_id }}；对话修订：{{ detail.revision }}
    </p>
    <p>
      结果版本：{{ detail.target.source === 'raw' ? '原始结果' : '正式复核' }} /
      {{ detail.target.source === 'raw' ? detail.target.raw_version : detail.target.revision_id }}
    </p>
    <p v-if="detail.stale" role="status">此对话基于旧版本，内容不能代表当前复核结果。</p>
    <p v-if="!detail.messages.length">尚无消息。</p>
    <ol>
      <li
        v-for="(message, index) in detail.messages"
        :key="`${detail.conversation_id}/${detail.revision}/${index}`"
      >
        <strong>{{
          { system: '上下文说明', user: '我的提问', assistant: '助手回复' }[message.role]
        }}</strong>
        <p class="message-text">{{ message.content }}</p>
      </li>
    </ol>
    <ConversationRename
      :key="detail.conversation_id + '/title'"
      :client="client"
      :detail="detail"
      :writable="
        canEdit &&
        !disabled &&
        !chatLocked &&
        !branchLocked &&
        !lifecycleLocked &&
        !blankLocked &&
        !active
      "
      :generation="generation"
      @lock="titleLocked = $event"
      @changed="changed"
    />
    <ConversationComposer
      :key="detail.conversation_id"
      :client="client"
      :detail="detail"
      :writable="canEdit"
      :disabled="disabled || titleLocked || branchLocked || lifecycleLocked || blankLocked"
      :generation="generation"
      @lock="chatLocked = $event"
      @changed="changed"
    />
    <ConversationBranch
      :key="detail.conversation_id + '/branch'"
      :client="client"
      :detail="detail"
      :writable="canEdit"
      :disabled="disabled || titleLocked || chatLocked || lifecycleLocked || blankLocked"
      :generation="generation"
      @lock="branchLocked = $event"
      @changed="changed"
    />
    <ConversationBlank
      :key="detail.conversation_id + '/blank'"
      :client="client"
      :detail="detail"
      :writable="canEdit"
      :disabled="disabled || titleLocked || chatLocked || branchLocked || lifecycleLocked || active"
      :generation="generation"
      @lock="blankLocked = $event"
      @changed="changed"
    />
    <ConversationLifecycleActions
      :key="detail.conversation_id + '/lifecycle'"
      :client="client"
      :detail="detail"
      :writable="writable"
      :disabled="disabled || titleLocked || chatLocked || branchLocked || blankLocked"
      :generation="generation"
      @lock="lifecycleLocked = $event"
      @changed="changed"
      @refresh="emit('refresh')"
    />
    <ConversationExport :detail="detail" />
  </article>
</template>
<style scoped>
.conversation-record {
  min-width: 0;
  overflow-wrap: anywhere;
}

.message-text {
  white-space: pre-wrap;
}
</style>
