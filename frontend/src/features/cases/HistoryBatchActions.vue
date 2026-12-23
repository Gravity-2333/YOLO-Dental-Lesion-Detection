<script setup lang="ts">
import { ArchiveRestore, Check, Trash2 } from '@lucide/vue'
import { computed, onScopeDispose, shallowRef, watch } from 'vue'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import type { HistoryRecycleApi, HistoryKind, HistoryBatchPreview } from './historyRecycleApi'
const props = defineProps<{
  api: HistoryRecycleApi
  kind: HistoryKind
  patient: string
  trashed: boolean
  writable: boolean
  previewDisabled?: boolean
}>()
const emit = defineEmits<{ lock: [value: boolean]; changed: [trashed: boolean, count: number] }>()
const preview = shallowRef<HistoryBatchPreview | null>(null)
const loading = shallowRef(false),
  error = shallowRef<ApiFailure | null>(null)
const command = useWriteCommand(props.api.batch)
const locked = computed(() => loading.value || !!preview.value || command.locked.value)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
const controller = new AbortController()
async function prepare() {
  if (locked.value || props.previewDisabled || !props.writable || !props.patient) return
  loading.value = true
  error.value = null
  try {
    const result = await props.api.preview(
      props.kind,
      props.patient,
      props.trashed,
      controller.signal,
    )
    if (!controller.signal.aborted) preview.value = result
  } catch (cause) {
    if (!controller.signal.aborted) error.value = asApiFailure(cause)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}
async function apply() {
  const value = preview.value
  if (!value || !value.entries.length || command.locked.value || !props.writable) return
  const result = await command.execute({
    kind: value.kind,
    patient_reference: value.patient_reference,
    trashed: value.trashed,
    entries: value.entries.map((item) => ({ ...item })),
  })
  if (controller.signal.aborted) return
  if (!command.uncertain.value) preview.value = null
  if (result) emit('changed', result.trashed, result.count)
}
async function retry() {
  if (!props.writable || command.busy.value || !command.uncertain.value) return
  const result = await command.retry()
  if (controller.signal.aborted) return
  if (!command.uncertain.value) preview.value = null
  if (result) emit('changed', result.trashed, result.count)
}
onScopeDispose(() => controller.abort())
</script>
<template>
  <div class="batch-actions">
    <div class="batch-tools">
      <slot />
      <button
        class="button"
        type="button"
        :disabled="locked || previewDisabled || !writable || !patient"
        @click="prepare"
      >
        <component :is="trashed ? Trash2 : ArchiveRestore" :size="16" aria-hidden="true" />
        {{ trashed ? '回收当前患者历史' : '恢复当前患者历史' }}
      </button>
      <p v-if="!writable" class="muted">批量操作需要当前编辑权限。</p>
      <p v-else-if="!patient && !previewDisabled" class="muted">先选择患者，再进行批量操作。</p>
    </div>
    <p v-if="loading" role="status">正在读取操作范围…</p>
    <p v-if="error" role="alert">{{ error.message }}</p>
    <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
    <template v-if="preview">
      <p>
        患者 {{ preview.patient_reference }}：本次将{{ preview.trashed ? '回收' : '恢复' }}
        {{ preview.entries.length }} 条历史。
      </p>
      <p>跳过 {{ preview.skipped_running }} 条运行中任务。关联影像、病例、报告及结果均保留。</p>
      <details>
        <summary>查看本次固定名单</summary>
        <ul>
          <li v-for="entry in preview.entries" :key="entry.resource_id">{{ entry.resource_id }}</li>
        </ul>
      </details>
      <button
        class="button"
        type="button"
        :disabled="command.locked.value || !writable || !preview.entries.length"
        @click="apply"
      >
        <Check :size="16" aria-hidden="true" />
        确认本次操作
      </button>
      <button class="button" type="button" :disabled="command.locked.value" @click="preview = null">
        取消
      </button>
    </template>
    <template v-if="command.uncertain.value">
      <p role="alert">操作结果尚未确认。重试将使用原名单和原请求，不包含后来新增的记录。</p>
      <button
        class="button"
        type="button"
        :disabled="command.busy.value || !writable"
        @click="retry"
      >
        重试原批量操作
      </button>
    </template>
  </div>
</template>
<style scoped>
.batch-actions {
  display: grid;
  min-width: 0;
  justify-items: start;
  gap: var(--space-3);
}

.batch-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}
</style>
