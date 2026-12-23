<script setup lang="ts">
import { ArchiveRestore, Trash2 } from '@lucide/vue'
import { computed, onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import type { ReportsApi, ReportLifecycleState } from './reportsApi'
import { asApiFailure, readFailureMessage } from '@/shared/api/errors'
type Location = ReportLifecycleState['state']
const props = defineProps<{
  api: ReportsApi
  reportId: string
  writable: boolean
  listedIn?: Location
}>()
const emit = defineEmits<{
  lock: [value: boolean]
  state: [value: ReportLifecycleState]
  changed: [location: Location]
}>()
const state = shallowRef<ReportLifecycleState | null>(null)
const error = ref('')
const busy = ref(false),
  uncertain = ref(false)
const controller = new AbortController()
const locked = computed(() => busy.value || uncertain.value)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
async function check() {
  if (busy.value) return
  const listed = props.listedIn ?? (uncertain.value ? state.value?.state : undefined)
  let relocated: Location | undefined
  busy.value = true
  error.value = ''
  try {
    const result = await props.api.lifecycle(props.reportId, controller.signal)
    if (controller.signal.aborted) return
    state.value = result
    uncertain.value = false
    emit('state', result)
    if (listed && listed !== result.state) relocated = result.state
  } catch (cause) {
    if (!controller.signal.aborted) error.value = readFailureMessage(asApiFailure(cause))
  } finally {
    if (!controller.signal.aborted) busy.value = false
  }
  if (relocated) emit('changed', relocated)
}
async function change() {
  if (locked.value || !props.writable || !state.value) return
  const trashed = state.value.state === 'active'
  if (
    !window.confirm(
      trashed
        ? `将报告「${props.reportId}」移入回收站？文件会保留，仍可查看和下载。`
        : `将报告「${props.reportId}」恢复到正常列表？`,
    )
  )
    return
  const expected = state.value.revision
  busy.value = true
  error.value = ''
  let confirmed: Location | undefined
  try {
    const result = await props.api.recycle(
      props.reportId,
      { expected_revision: expected, trashed },
      controller.signal,
    )
    if (controller.signal.aborted) return
    state.value = result
    emit('state', result)
    confirmed = result.state
  } catch (cause) {
    if (controller.signal.aborted) return
    const failure = asApiFailure(cause)
    error.value = failure.message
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
  if (confirmed) emit('changed', confirmed)
}
onMounted(() => void check())
onScopeDispose(() => controller.abort())
</script>
<template>
  <div class="recycle-actions" :aria-busy="busy">
    <p v-if="state && !uncertain" role="status">
      {{ state.state === 'trashed' ? '报告在回收站中，仍可查看和下载。' : '报告处于正常列表。' }}
    </p>
    <p v-if="busy" role="status">正在确认报告回收状态…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="uncertain" role="alert">操作结果尚未确认，请核对服务器状态。</p>
    <div class="actions">
      <button class="button" type="button" :disabled="busy" @click="check">核对服务器状态</button>
      <button
        v-if="state && !uncertain"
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
        {{ state.state === 'trashed' ? '恢复报告' : '移入回收站' }}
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
