<script setup lang="ts">
import { ArchiveRestore, Trash2 } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import {
  createConversationsApi,
  lifecycleSource,
  type LifecycleSource,
  type AnyConversationDetail,
} from './conversationsApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  detail: AnyConversationDetail
  writable: boolean
  disabled?: boolean
  generation: number
}>()
const emit = defineEmits<{
  lock: [value: boolean]
  changed: [value: AnyConversationDetail]
  refresh: []
}>()
const api = createConversationsApi(props.client)
const command = useWriteCommand(
  (body: { expected: LifecycleSource; trashed: boolean }, key, signal) =>
    api.lifecycle(body.expected, body.trashed, key, signal),
)
const confirmed = ref(false),
  mustRefresh = ref(false)
const trashed = computed(() => props.detail.lifecycle_state === 'trashed')
const active = computed(
  () =>
    props.detail.capability === 'version_context' &&
    ['queued', 'running', 'cancelling'].includes(props.detail.generation?.status ?? ''),
)
const unavailable = computed(
  () =>
    !props.writable || props.disabled || command.locked.value || active.value || mustRefresh.value,
)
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
    if (!command.locked.value) {
      confirmed.value = false
      mustRefresh.value = false
    }
  },
)
function accept(value: AnyConversationDetail | null) {
  if (value) {
    confirmed.value = false
    mustRefresh.value = false
    emit('changed', value)
  } else if (!command.uncertain.value) mustRefresh.value = true
}
async function change() {
  if (unavailable.value || !confirmed.value) return
  accept(
    await command.execute({ expected: lifecycleSource(props.detail), trashed: !trashed.value }),
  )
}
async function retry() {
  if (!props.writable || props.disabled || command.busy.value || !command.uncertain.value) return
  accept(await command.retry())
}
</script>
<template>
  <section aria-label="对话回收与恢复">
    <p v-if="trashed" role="status">此对话已在回收站，仅供阅读和导出；恢复后可以继续编辑。</p>
    <p v-else>回收保留消息、版本和生成记录，不删除关联病例或影像，也不自动永久清理。</p>
    <p v-if="active">正在生成或取消中，结束后才能回收。</p>
    <label
      ><input v-model="confirmed" type="checkbox" :disabled="unavailable" />我确认{{
        trashed ? '恢复' : '回收'
      }}对话“{{ detail.title }}”</label
    >
    <button class="button" type="button" :disabled="unavailable || !confirmed" @click="change">
      <component :is="trashed ? ArchiveRestore : Trash2" :size="16" aria-hidden="true" />
      {{ trashed ? '恢复对话' : '移入对话回收站' }}
    </button>
    <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
    <template v-if="command.uncertain.value">
      <p role="alert">回收或恢复结果尚未确认。请重试原操作，确认后再切换对话。</p>
      <button
        class="button"
        type="button"
        :disabled="!writable || disabled || command.busy.value"
        @click="retry"
      >
        重试原回收或恢复请求
      </button>
    </template>
    <template v-else-if="mustRefresh">
      <p>会话或记录状态已变化，请重新读取并确认。</p>
      <button
        class="button"
        type="button"
        :disabled="disabled || command.locked.value"
        @click="emit('refresh')"
      >
        重新读取或选择对话
      </button>
    </template>
  </section>
</template>
