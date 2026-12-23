<script setup lang="ts">
import { ArchiveRestore, Trash2 } from '@lucide/vue'
import { computed, onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import type { HistoryRecycleApi, HistoryState, HistoryKind } from './historyRecycleApi'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
const props = defineProps<{
  api: HistoryRecycleApi
  resourceId: string
  writable: boolean
  kind: HistoryKind
  listedAsTrashed: boolean
  recordLabel: string
}>()
const emit = defineEmits<{
  lock: [value: boolean]
  state: [value: HistoryState]
  changed: [trashed: boolean, count: number]
}>()
const state = shallowRef<HistoryState | null>(null)
const error = shallowRef<ApiFailure | null>(null)
const busy = ref(false),
  uncertain = ref(false),
  message = ref('')
const controller = new AbortController()
const locked = computed(() => busy.value || uncertain.value)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
async function check() {
  if (busy.value) return
  busy.value = true
  error.value = null
  let relocated: HistoryState | null = null
  try {
    const result = await props.api.state(props.kind, props.resourceId, controller.signal)
    if (controller.signal.aborted) return
    state.value = result
    uncertain.value = false
    message.value = '已核对服务器当前状态。'
    emit('state', result)
    if ((result.state === 'trashed') !== props.listedAsTrashed) relocated = result
  } catch (cause) {
    if (!controller.signal.aborted) error.value = asApiFailure(cause)
  } finally {
    if (!controller.signal.aborted) busy.value = false
  }
  if (relocated) emit('changed', relocated.state === 'trashed', 1)
}
async function change() {
  if (locked.value || !props.writable || !state.value) return
  const trashed = state.value.state === 'active'
  if (
    !window.confirm(
      trashed
        ? `将「${props.recordLabel}」移入历史回收站？关联影像、病例、报告和任务结果都会保留。`
        : `将「${props.recordLabel}」恢复到正常历史列表？`,
    )
  )
    return
  const expected = state.value.revision
  busy.value = true
  error.value = null
  message.value = ''
  let succeeded = false
  try {
    const result = await props.api.change(
      props.kind,
      props.resourceId,
      { expected_revision: expected, trashed },
      controller.signal,
    )
    if (controller.signal.aborted) return
    state.value = result
    emit('state', result)
    succeeded = true
  } catch (cause) {
    if (controller.signal.aborted) return
    const failure = asApiFailure(cause)
    error.value = failure
    // No automatic replay, including after authority changes or a lost response.
    uncertain.value = !(
      failure.kind === 'client' ||
      (failure.kind === 'http' &&
        failure.status !== null &&
        failure.status >= 400 &&
        failure.status < 500)
    )
    if (!uncertain.value) state.value = null
  } finally {
    if (!controller.signal.aborted) busy.value = false
  }
  if (succeeded) emit('changed', trashed, 1)
}
onMounted(() => void check())
onScopeDispose(() => controller.abort())
</script>
<template>
  <div class="recycle-actions" :aria-busy="busy">
    <p v-if="state">
      {{
        state.state === 'trashed' ? '历史记录在回收站中，关联数据保留。' : '历史记录处于正常列表。'
      }}
    </p>
    <p v-if="error" role="alert">{{ error.message }}</p>
    <p v-if="uncertain" role="alert">操作结果尚未确认，请先核对服务器状态；不会自动重发操作。</p>
    <p v-if="message" class="muted" role="status">{{ message }}</p>
    <div class="actions">
      <button class="button" type="button" :disabled="busy" @click="check">核对服务器状态</button>
      <button
        v-if="state"
        class="button"
        type="button"
        :disabled="locked || !writable"
        @click="change"
      >
        <component
          :is="state.state === 'trashed' ? ArchiveRestore : Trash2"
          :size="16"
          aria-hidden="true"
        />
        {{ state.state === 'trashed' ? '恢复历史记录' : '移入回收站' }}
      </button>
    </div>
    <p v-if="!writable" class="muted">修改回收状态需要当前编辑权限。</p>
  </div>
</template>
<style scoped>
.recycle-actions {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-5);
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
}
</style>
