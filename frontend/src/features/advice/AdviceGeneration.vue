<script setup lang="ts">
import { ClipboardCheck, RefreshCw } from '@lucide/vue'
import { computed, nextTick, ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { adviceSourceKey, matchesAdviceTarget, type AdviceRequest } from './adviceApi'
import { useAdviceGeneration } from './useAdviceGeneration'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  source: Omit<AdviceRequest, 'mode'>
  hasDraft: boolean
  writable: boolean
  disabled: boolean
  selectedId?: string | null
}>()
const emit = defineEmits<{
  lock: [locked: boolean]
  submitReview: []
  select: [id: string | null]
}>()
const job = useAdviceGeneration(props.client)
const choosing = ref(false)
const generateButton = ref<HTMLButtonElement | null>(null)
const confirmation = ref<HTMLDivElement | null>(null)
const mode = ref<'local' | 'ai'>('local')
const includeInReport = computed({
  get: () => !!props.selectedId && props.selectedId === job.acceptedId.value,
  set: (value: boolean) => emit('select', value && usable.value ? job.acceptedId.value : null),
})
const label = computed(() =>
  props.source.target.source === 'reviewed' ? '上次正式结果' : '未经复核的原始结果',
)
const current = computed(() => {
  const detail = job.detail.value
  return (
    !!detail &&
    !detail.stale &&
    matchesAdviceTarget(detail, { ...props.source, mode: detail.requested_mode })
  )
})
const usable = computed(() => current.value && job.detail.value?.status === 'succeeded')
const terminal = computed(
  () =>
    !!job.detail.value && ['succeeded', 'failed', 'interrupted'].includes(job.detail.value.status),
)
watch(job.command.locked, (locked) => emit('lock', locked), { flush: 'sync' })
watch(
  usable,
  (value) => {
    if (!value && includeInReport.value) emit('select', null)
  },
  { flush: 'sync' },
)
watch(
  () => adviceSourceKey(props.source),
  () => {
    choosing.value = false
    if (includeInReport.value) emit('select', null)
  },
)
async function generate(confirmed = false) {
  if (!props.writable || props.disabled || job.command.locked.value || job.acceptedId.value) return
  if (!confirmed && (props.hasDraft || mode.value === 'ai')) {
    choosing.value = true
    await nextTick()
    confirmation.value?.focus()
    return
  }
  choosing.value = false
  await job.submit({ ...props.source, mode: mode.value })
}
async function cancelConfirmation() {
  choosing.value = false
  await nextTick()
  generateButton.value?.focus()
}
function submitReview() {
  if (!props.writable || props.disabled || job.command.locked.value) return
  choosing.value = false
  emit('submitReview')
}
function reset() {
  const selected = includeInReport.value
  if (job.reset() && selected) emit('select', null)
}
</script>
<template>
  <section class="advice-generation" aria-label="辅助建议">
    <h3>辅助建议</h3>
    <p>建议仅供辅助阅片，不构成诊断或处方。未提交草稿不参与生成。</p>
    <template v-if="!job.acceptedId.value">
      <p>依据{{ label }}生成。</p>
      <label class="field"
        >建议来源
        <select v-model="mode" :disabled="disabled || job.command.locked.value || choosing">
          <option value="local">本地建议（离线）</option>
          <option value="ai">AI 建议</option>
        </select>
      </label>
      <p v-if="mode === 'ai'">
        将检测类别、置信度、坐标、复核状态和提示词发送给主机配置的 AI
        服务。不发送影像、患者编号或文件路径。服务不可用时，会改用同一版本的本地建议。
      </p>
      <button
        v-if="!choosing"
        ref="generateButton"
        class="button"
        type="button"
        :disabled="!writable || disabled || job.command.locked.value"
        @click="generate()"
      >
        生成建议
      </button>
      <div
        v-else
        ref="confirmation"
        class="advice-confirm"
        role="group"
        aria-label="确认建议来源"
        tabindex="-1"
      >
        <p v-if="hasDraft">存在未提交草稿。可先提交复核，或保留草稿并使用{{ label }}。</p>
        <p v-if="mode === 'ai'">确认将上述文字发送给 AI 服务吗？</p>
        <div class="button-row">
          <button
            v-if="hasDraft"
            class="button"
            type="button"
            :disabled="!writable || disabled"
            @click="submitReview"
          >
            <ClipboardCheck :size="16" aria-hidden="true" />
            先提交复核
          </button>
          <button
            class="button button-primary"
            type="button"
            :disabled="!writable || disabled"
            @click="generate(true)"
          >
            确认使用{{ label }}生成{{ mode === 'ai' ? ' AI ' : '本地' }}建议
          </button>
          <button class="button" type="button" @click="cancelConfirmation">取消</button>
        </div>
      </div>
    </template>
    <p v-if="job.command.error.value" role="alert">{{ job.command.error.value.message }}</p>
    <template v-if="job.command.uncertain.value">
      <p role="alert">暂时无法确认是否已开始生成。请按原版本和来源重试，确认前无法切换。</p>
      <button
        class="button"
        type="button"
        :disabled="!writable || job.command.busy.value"
        @click="job.retry"
      >
        重试原建议请求
      </button>
    </template>
    <template v-if="job.acceptedId.value">
      <p>建议编号：{{ job.acceptedId.value }}</p>
      <template v-if="job.detail.value">
        <p>
          版本：{{ job.detail.value.target.source === 'raw' ? '原始结果' : '正式复核' }} /
          {{
            job.detail.value.target.source === 'raw'
              ? job.detail.value.target.raw_version
              : job.detail.value.target.revision_id
          }}
        </p>
        <p role="status">
          状态：{{
            {
              queued: '等待生成',
              running: '生成中',
              succeeded: '完成',
              failed: '失败',
              interrupted: '已中断',
            }[job.detail.value.status]
          }}
        </p>
        <p v-if="!current" role="alert">此建议已过期或来自其他结果版本，不能用于当前报告。</p>
        <p>
          实际来源：{{
            job.detail.value.provider === 'ai'
              ? 'AI'
              : job.detail.value.provider === 'local'
                ? '本地'
                : '尚未生成'
          }}
        </p>
        <p v-if="job.detail.value.warning_code" role="alert">
          提示：{{ job.detail.value.warning_code }}。请核对实际建议来源。
        </p>
        <p class="advice-text">{{ job.detail.value.text }}</p>
        <label v-if="usable"
          ><input
            v-model="includeInReport"
            type="checkbox"
            :disabled="disabled"
          />将这份同版本建议用于新报告</label
        >
      </template>
      <p v-if="job.error.value" role="alert">{{ job.error.value.message }}</p>
      <button class="button" type="button" :disabled="job.checking.value" @click="job.refresh">
        <RefreshCw :size="16" aria-hidden="true" />
        查询建议状态
      </button>
      <button
        v-if="terminal"
        class="button"
        type="button"
        :disabled="job.checking.value || disabled"
        @click="reset"
      >
        生成另一份建议
      </button>
    </template>
  </section>
</template>
<style scoped>
.advice-generation {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  background: var(--surface);
  gap: var(--space-3);
  margin-block: var(--space-4);
  padding: var(--space-4);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  overflow-wrap: anywhere;
}

.advice-generation h3 {
  font-size: 16px;
}

.field {
  max-width: 22rem;
}

.advice-generation > .button {
  justify-self: start;
}

.advice-confirm {
  padding-top: var(--space-3);
  border-top: 1px solid var(--border);
  display: grid;
  gap: var(--space-2);
}

.advice-confirm .button {
  white-space: normal;
}

.advice-text {
  white-space: pre-wrap;
}
</style>
