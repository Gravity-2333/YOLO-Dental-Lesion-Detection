<script setup lang="ts">
import { ClipboardCheck, FilePlus, X } from '@lucide/vue'
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { useReportGeneration } from './useReportGeneration'
import { reportVersion, type ReportRequest } from './reportsApi'
import ReportIdentifier from './ReportIdentifier.vue'
import ReportJobStatus from './ReportJobStatus.vue'
import ReportFileDownload from './ReportFileDownload.vue'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  generation?: number
  source: Omit<ReportRequest, 'format' | 'advice_id'>
  hasDraft: boolean
  writable: boolean
  disabled: boolean
  adviceId?: string | null
}>()
const emit = defineEmits<{ lock: [locked: boolean]; submitReview: [] }>()
const job = useReportGeneration(props.client)
const heading = useTemplateRef<HTMLHeadingElement>('heading')
const formatSelect = useTemplateRef<HTMLSelectElement>('formatSelect')
defineExpose({ focusHeading: () => heading.value?.focus() })
const format = ref<ReportRequest['format']>('docx')
const choosing = ref(false)
const held = computed(() => (job.command.locked.value ? job.original.value : null))
const displayedSource = computed(() => held.value ?? props.source)
const displayedAdvice = computed(() => (held.value ? held.value.advice_id : props.adviceId))
const label = computed(() =>
  displayedSource.value.target.source === 'reviewed' ? '上次正式结果' : '未经复核的原始结果',
)
function sourceKey({ task_id, image_id, model_id, target }: typeof props.source) {
  return JSON.stringify([task_id, image_id, model_id, target.source, reportVersion(target)])
}
const currentKey = computed(() => sourceKey(props.source))
const versionChanged = computed(
  () => !!job.original.value && sourceKey(job.original.value) !== currentKey.value,
)
watch(
  [currentKey, format, () => props.hasDraft, () => props.adviceId, () => props.writable],
  () => {
    choosing.value = false
  },
)
watch(job.command.locked, (value) => emit('lock', value), { flush: 'sync' })
async function generate(confirmed = false) {
  if (!props.writable || props.disabled || job.command.locked.value || job.acceptedId.value) return
  if (props.hasDraft && !confirmed) {
    choosing.value = true
    return
  }
  choosing.value = false
  await job.submit({
    ...props.source,
    format: format.value,
    ...(props.adviceId ? { advice_id: props.adviceId } : {}),
  })
}
function submitReview() {
  if (props.disabled || !props.writable || job.command.locked.value) return
  choosing.value = false
  emit('submitReview')
}
async function retry() {
  if (props.writable) await job.retry()
}
async function reset(event: MouseEvent) {
  const followFocus = document.activeElement === event.currentTarget
  if (!job.reset() || !followFocus) return
  await nextTick()
  if (document.activeElement !== document.body) return
  if (props.disabled) heading.value?.focus()
  else formatSelect.value?.focus()
}
</script>
<template>
  <section class="report-export" aria-label="生成报告">
    <h3 ref="heading" tabindex="-1">
      {{ job.acceptedId.value ? '本次报告' : '导出当前模型结果' }}
    </h3>
    <p v-if="!job.acceptedId.value">
      {{ displayedSource.model_id }} · {{ label }}
      {{ reportVersion(displayedSource.target).slice(0, 8) }}。未提交草稿不参与导出。
    </p>
    <p v-if="!job.acceptedId.value">
      辅助建议：{{ displayedAdvice ? '包含已选择的同版本建议' : '未选择建议' }}。
      <template v-if="displayedAdvice && format === 'png'">
        建议正文保存在 PNG 元数据中，图片上不显示正文。
      </template>
    </p>
    <details v-if="!job.acceptedId.value && displayedAdvice">
      <summary>查看所选建议编号</summary>
      <ReportIdentifier :value="displayedAdvice" />
    </details>
    <label v-if="!job.acceptedId.value" class="field"
      >文件格式<select
        ref="formatSelect"
        v-model="format"
        :disabled="disabled || job.command.locked.value"
      >
        <option value="docx">Word 报告</option>
        <option value="zip">ZIP 报告包</option>
        <option value="png">结果图（PNG）</option>
      </select></label
    >
    <button
      v-if="!job.acceptedId.value"
      class="button"
      :class="{ 'button-primary': !choosing }"
      type="button"
      :aria-expanded="hasDraft ? choosing : undefined"
      :disabled="!choosing && (!writable || disabled || job.command.locked.value)"
      @click="choosing ? (choosing = false) : generate()"
    >
      <template v-if="choosing"><X :size="16" aria-hidden="true" />取消导出</template>
      <template v-else><FilePlus :size="16" aria-hidden="true" />生成报告</template>
    </button>
    <div
      v-if="choosing && hasDraft"
      class="draft-choices"
      role="group"
      aria-label="处理导出前的草稿"
    >
      <p>存在未提交复核内容。可先提交复核再生成报告，或保留草稿，仅导出{{ label }}。</p>
      <div class="button-row">
        <button
          class="button"
          type="button"
          :disabled="disabled || !writable"
          @click="submitReview"
        >
          <ClipboardCheck :size="16" aria-hidden="true" />
          先提交复核
        </button>
        <button
          class="button"
          type="button"
          :disabled="disabled || !writable"
          @click="generate(true)"
        >
          仅导出{{ label }}并保留草稿
        </button>
      </div>
    </div>
    <p v-if="job.command.error.value" role="alert">{{ job.command.error.value.message }}</p>
    <button
      v-if="job.command.uncertain.value"
      class="button"
      type="button"
      :disabled="!writable || job.command.busy.value"
      @click="retry"
    >
      重试原报告请求
    </button>
    <p v-if="job.command.uncertain.value" role="alert">
      暂时无法确认是否已开始导出。请按原版本和格式重试，确认前无法切换。
    </p>
    <template v-if="job.acceptedId.value">
      <ReportJobStatus
        :report-id="job.acceptedId.value"
        :detail="job.detail.value"
        :version-changed="versionChanged"
        :selected-advice-id="adviceId"
        :has-draft="hasDraft"
        :error="job.error.value"
        :checking="job.checking.value"
        @refresh="job.refresh"
      />
      <ReportFileDownload
        v-if="job.detail.value"
        :key="generation"
        :client="client"
        :report="job.detail.value"
      />
      <button
        v-if="
          job.detail.value &&
          ['succeeded', 'failed', 'interrupted'].includes(job.detail.value.status)
        "
        class="button report-reset"
        type="button"
        :disabled="job.checking.value"
        @click="reset"
      >
        <FilePlus :size="16" aria-hidden="true" />
        开始新的导出
      </button>
    </template>
  </section>
</template>
<style scoped>
.report-export {
  display: grid;
  background: var(--surface);
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
  margin-block: var(--space-4);
  padding: var(--space-4);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  overflow-wrap: anywhere;
}

.report-export h3 {
  font-size: 16px;
}

.field {
  max-width: 22rem;
}

.draft-choices .button-row {
  margin-top: var(--space-2);
}

.draft-choices .button {
  white-space: normal;
}

.report-export > .button {
  justify-self: start;
}
</style>
