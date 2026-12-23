<script setup lang="ts">
import { ArchiveRestore, Trash2 } from '@lucide/vue'
import { computed, nextTick, onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import type { CasesApi, CaseLifecycleState } from './casesApi'
import { asApiFailure, readFailureMessage } from '@/shared/api/errors'
const props = defineProps<{
  api: CasesApi
  caseId: string
  title: string
  writable: boolean
  generation: number
}>()
const emit = defineEmits<{
  lock: [value: boolean]
  state: [value: CaseLifecycleState | null]
}>()
const state = shallowRef<CaseLifecycleState | null>(null)
const error = ref('')
const phase = ref<'idle' | 'reading' | 'writing'>('idle')
const uncertain = ref(false)
const controller = new AbortController()
const busy = computed(() => phase.value !== 'idle')
const locked = computed(() => phase.value === 'writing' || uncertain.value)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
function setState(value: CaseLifecycleState | null) {
  state.value = value
  emit('state', value)
}
async function readLocation() {
  const { caseId, generation } = props
  try {
    return await props.api.lifecycle(caseId, controller.signal)
  } catch (cause) {
    const failure = asApiFailure(cause)
    if (!uncertain.value || failure.kind !== 'cancelled' || failure.code !== 'context_changed')
      throw cause
    // Reconnecting can supersede a queued read before it reaches the server.
    await nextTick()
    if (controller.signal.aborted || props.caseId !== caseId || props.generation === generation)
      throw cause
    return props.api.lifecycle(caseId, controller.signal)
  }
}
async function check() {
  if (busy.value) return
  phase.value = 'reading'
  error.value = ''
  setState(null)
  try {
    const result = await readLocation()
    if (controller.signal.aborted) return
    uncertain.value = false
    setState(result)
  } catch (cause) {
    if (controller.signal.aborted) return
    const failure = asApiFailure(cause)
    error.value =
      failure.kind === 'cancelled'
        ? '会话已变化，请重新核对病例状态。'
        : readFailureMessage(failure)
  } finally {
    if (!controller.signal.aborted) phase.value = 'idle'
  }
}
async function change() {
  if (busy.value || uncertain.value || !props.writable || !state.value) return
  const trashed = state.value.state === 'active'
  const name = props.title || '未命名病例'
  if (
    !window.confirm(
      (trashed
        ? `将「${name}」移入回收站？影像、草稿和正式结果会保留，恢复前不能继续编辑。`
        : `将「${name}」恢复到在档病例列表，并重新允许编辑？`) + `\n病例编号：${props.caseId}`,
    )
  )
    return
  const expected = state.value.revision
  phase.value = 'writing'
  error.value = ''
  setState(null)
  let confirmed: CaseLifecycleState | null = null
  try {
    confirmed = await props.api.recycle(
      props.caseId,
      { expected_revision: expected, trashed },
      controller.signal,
    )
  } catch (cause) {
    if (controller.signal.aborted) return
    const failure = asApiFailure(cause)
    // No automatic replay, including after authority changes or a lost response.
    uncertain.value = !(
      failure.kind === 'client' ||
      (failure.kind === 'http' &&
        failure.status !== null &&
        failure.status >= 400 &&
        failure.status < 500)
    )
    if (!uncertain.value || failure.kind === 'protocol') error.value = failure.message
  } finally {
    if (!controller.signal.aborted) phase.value = 'idle'
  }
  if (confirmed && !controller.signal.aborted) setState(confirmed)
}
onMounted(() => void check())
onScopeDispose(() => controller.abort())
</script>
<template>
  <div class="recycle-actions" :aria-busy="busy">
    <p v-if="state" role="status">
      {{ state.state === 'trashed' ? '病例在回收站中，仅供查看。' : '病例处于正常列表。' }}
    </p>
    <p v-if="phase === 'reading'" role="status">正在核对病例所在列表…</p>
    <p v-if="phase === 'writing'" role="status">正在更改病例回收状态…</p>
    <div v-if="uncertain || error" role="alert">
      <p v-if="uncertain">
        「{{ title || '未命名病例' }}」的操作结果尚未确认，请先核对服务器状态。
      </p>
      <p v-if="error">{{ error }}</p>
    </div>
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
        {{ state.state === 'trashed' ? '恢复病例' : '移入回收站' }}
      </button>
    </div>
    <p v-if="!writable && !uncertain" class="muted">修改回收状态需要当前编辑权限。</p>
  </div>
</template>
<style scoped>
.recycle-actions {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-5);
  overflow-wrap: anywhere;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
}
</style>
