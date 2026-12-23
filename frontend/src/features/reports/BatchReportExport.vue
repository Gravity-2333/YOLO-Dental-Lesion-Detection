<script setup lang="ts">
import { FilePlus, Files, ListChecks, X } from '@lucide/vue'
import { computed, nextTick, onMounted, onScopeDispose, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, RouterLink, useRouter } from 'vue-router'
import { readWorkbenchPosition, type WorkbenchPosition } from '@/shared/workbenchPosition'
import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { createRequestScope } from '@/shared/api/requestScope'
import { asApiFailure, readFailureMessage } from '@/shared/api/errors'
import { useBatchReportGeneration } from './useBatchReportGeneration'
import { useBatchSelection } from './batchSelectionDrafts'
import type { BatchReportRequest } from './reportsApi'
import {
  batchTarget,
  reconcileChoices,
  type BatchCandidate,
  type BatchChoice,
} from './batchReportChoices'
import ReportIdentifier from './ReportIdentifier.vue'
import ReportFileDownload from './ReportFileDownload.vue'
import ReportJobStatus from './ReportJobStatus.vue'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  task: components['schemas']['TaskDetail']
  position: WorkbenchPosition | null
  writable: boolean
  disabled: boolean
  generation: number
  loadOptions: (
    task: components['schemas']['TaskDetail'],
    signal: AbortSignal,
    onProgress: (completed: number) => void,
  ) => Promise<BatchCandidate[]>
}>()
const emit = defineEmits<{ lock: [value: boolean] }>()
const router = useRouter()
const { saved, remember, clear } = useBatchSelection(props.task.task_id)
const job = useBatchReportGeneration(props.client)
const rows = ref<BatchChoice[]>([])
const loaded = ref(false),
  loading = ref(false),
  error = ref(''),
  consent = ref(false),
  missingSelection = ref(false)
const format = ref<BatchReportRequest['format']>(saved?.format ?? 'docx')
const hasChanges = computed(() => rows.value.some((row) => row.versionChanged))
const currentImage = computed(() => {
  const ordinal = props.position?.ordinal
  return ordinal !== undefined &&
    rows.value.some((row) => row.ordinal === ordinal) &&
    rows.value.some((row) => row.ordinal !== ordinal)
    ? ordinal
    : null
})
const previousCount = saved?.rows.filter((row) => row.enabled).length ?? 0
const preparedGeneration = ref(-1)
const completed = ref(0)
const readNotice = ref('')
const heading = ref<HTMLElement | null>(null)
const selectionList = ref<HTMLFieldSetElement | null>(null)
const readButton = ref<HTMLButtonElement | null>(null)
const formatSelect = ref<HTMLSelectElement | null>(null)
const scope = createRequestScope()
const resultCount = computed(() =>
  props.task.items.reduce((total, item) => total + (item.result_refs?.models?.length ?? 0), 0),
)
const active = computed(() => ['queued', 'running'].includes(props.task.status))
const locked = computed(() => job.command.locked.value || loading.value)
const frozen = computed(() => props.disabled || locked.value || !!job.acceptedId.value)
const chosen = computed(() => rows.value.filter((row) => row.enabled))
const submissionSummary = computed(() => {
  const first = chosen.value[0]
  if (!first) return '请先勾选要导出的模型结果。'
  const imageCount = new Set(chosen.value.map((row) => row.imageId)).size
  const images = imageCount === 1 ? `第 ${first.ordinal + 1} 张影像` : `这 ${imageCount} 张影像`
  return `将导出${images}的 ${chosen.value.length} 份模型结果。`
})
const hasDraft = computed(() => chosen.value.some((row) => row.hasDraft))
onMounted(async () => {
  if (!saved?.fromReview) return
  await nextTick()
  const target = readButton.value?.disabled ? heading.value : readButton.value
  target?.focus({ preventScroll: true })
  target?.scrollIntoView?.({ block: 'center' })
})
watch(
  frozen,
  (blocked) => {
    if (!blocked && saved?.fromReview && !loaded.value && document.activeElement === heading.value)
      readButton.value?.focus()
  },
  { flush: 'post' },
)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
watch(
  () => props.generation,
  () => {
    const wasReading = loading.value
    scope.dispose()
    loading.value = false
    if (!job.command.locked.value && !job.acceptedId.value) {
      consent.value = false
      error.value = ''
      if (loaded.value) {
        for (const row of rows.value) row.adviceId = null
        readNotice.value = '编辑权限已变化。已保留导出范围和格式，请重新读取版本后核对所需建议。'
      } else if (wasReading) readNotice.value = '编辑权限已变化，请重新读取可导出版本。'
    }
  },
  { flush: 'sync' },
)
function selectionChanged(row: BatchChoice) {
  row.versionChanged = false
  consent.value = false
}
function locateChange() {
  const checkbox = selectionList.value?.querySelector('.version-change')?.closest('label')?.control
  checkbox?.focus({ preventScroll: true })
  checkbox?.scrollIntoView?.({ block: 'center' })
}
function selectRange(range: 'all' | 'none' | 'current') {
  if (frozen.value || (range === 'current' && currentImage.value === null)) return
  for (const row of rows.value) {
    row.enabled = range === 'all' || (range === 'current' && row.ordinal === currentImage.value)
    row.versionChanged = false
  }
  missingSelection.value = false
  consent.value = false
}
function setAdvice(row: BatchChoice, id: string | null) {
  if (!frozen.value && preparedGeneration.value === props.generation) row.adviceId = id
}
async function removeAdvice(row: BatchChoice, event: MouseEvent) {
  const group =
    event.currentTarget instanceof HTMLElement ? event.currentTarget.closest('.batch-advice') : null
  setAdvice(row, null)
  await nextTick()
  if (document.activeElement === document.body)
    group?.querySelector<HTMLButtonElement>('button:enabled')?.focus()
}
function changed(row: BatchChoice) {
  row.adviceId = null
  row.source = { ...row.source, target: batchTarget(row, row.useFormal) }
  consent.value = false
}
async function load() {
  if (frozen.value || active.value) return false
  const ticket = scope.begin()
  const generation = props.generation
  if (preparedGeneration.value >= 0 && preparedGeneration.value !== generation) {
    for (const row of rows.value) row.adviceId = null
  }
  loading.value = true
  completed.value = 0
  readNotice.value = ''
  error.value = ''
  preparedGeneration.value = -1
  consent.value = false
  try {
    const candidates = ticket.accept(
      await props.loadOptions(props.task, ticket.signal, (count) => {
        if (ticket.isCurrent()) completed.value = count
      }),
    )
    const refreshed = reconcileChoices(
      props.task.task_id,
      candidates,
      loaded.value ? rows.value : (saved?.rows ?? null),
    )
    clear()
    rows.value = refreshed.rows
    missingSelection.value = refreshed.missingSelection
    preparedGeneration.value = generation
    loaded.value = true
    return true
  } catch (cause) {
    if (ticket.isCurrent()) error.value = readFailureMessage(asApiFailure(cause))
    return false
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
function cancelRead() {
  scope.dispose()
  loading.value = false
  readNotice.value = loaded.value
    ? '已取消读取。已保留上次选择，重新核对版本后可生成报告。'
    : '已取消读取，可随时重新读取版本。'
}
async function generate() {
  if (
    !props.writable ||
    frozen.value ||
    active.value ||
    !chosen.value.length ||
    preparedGeneration.value !== props.generation ||
    (hasDraft.value && !consent.value)
  )
    return
  await job.submit({
    task_id: props.task.task_id,
    format: format.value,
    selections: chosen.value.map((row) => ({
      image_id: row.imageId,
      model_id: row.modelId,
      target: row.source.target,
      ...(row.adviceId ? { advice_id: row.adviceId } : {}),
    })),
  })
}
async function reset(event: MouseEvent) {
  if (!job.reset()) return
  const followFocus = document.activeElement === event.currentTarget
  const reading = load()
  await nextTick()
  if (followFocus && document.activeElement === document.body) readButton.value?.focus()
  if (await reading) {
    await nextTick()
    if (followFocus && document.activeElement === readButton.value) formatSelect.value?.focus()
  }
}
async function retry() {
  if (props.writable) await job.retry()
}
function beforeUnload(event: BeforeUnloadEvent) {
  if (job.command.locked.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
onBeforeRouteLeave(() => !job.command.locked.value)
onBeforeRouteUpdate(() => !job.command.locked.value)
window.addEventListener('beforeunload', beforeUnload)
onScopeDispose(() => {
  scope.dispose()
  if (loaded.value && !job.acceptedId.value) {
    const origin = readWorkbenchPosition(router.options.history.state)
    const fromReview =
      router.currentRoute.value.path === '/review' &&
      origin?.task === props.task.task_id &&
      origin.returnToBatch === true
    remember(rows.value, format.value, fromReview)
  }
  window.removeEventListener('beforeunload', beforeUnload)
  emit('lock', false)
})
</script>
<template>
  <section class="panel batch-export" aria-label="批量导出">
    <h2 ref="heading" tabindex="-1">导出本批结果</h2>
    <p v-if="!job.acceptedId.value">
      可导出合并 Word 或 ZIP。文件会列出全批影像的检测、病例保存及未完成状态。
    </p>
    <p v-if="active">本批尚未结束，结束后可以导出已有结果。</p>
    <p v-if="saved && !loaded" id="batch-resume">
      上次选择了 {{ previousCount }} 份结果（{{ format === 'zip' ? 'ZIP' : 'Word' }}）。
      重新读取后会保留版本未变的勾选。报告建议需重选。
    </p>
    <button
      v-if="!job.acceptedId.value"
      ref="readButton"
      class="button"
      type="button"
      :disabled="!loading && (frozen || active)"
      :aria-describedby="saved && !loaded ? 'batch-resume' : undefined"
      @click="loading ? cancelRead() : load()"
    >
      <X v-if="loading" :size="16" aria-hidden="true" />
      <ListChecks v-else :size="16" aria-hidden="true" />
      {{ loading ? '取消读取' : loaded || saved ? '重新读取版本与草稿' : '读取可导出版本' }}
    </button>
    <p v-if="loading" class="read-progress" role="status">
      <span>正在核对版本与草稿</span>
      <span v-if="resultCount" class="read-count">{{ completed }} / {{ resultCount }} 份结果</span>
    </p>
    <p v-else-if="readNotice && !job.acceptedId.value" role="status">{{ readNotice }}</p>
    <p v-if="error" role="alert">
      {{ error }}<template v-if="loaded || saved"> 已保留上次选择，请重新读取版本后生成。</template>
    </p>
    <p v-if="(hasChanges || missingSelection) && !job.acceptedId.value" role="status">
      部分已选版本已变更或不可用，请重新勾选需要导出的结果。
    </p>
    <p v-if="loaded && !rows.length">本批没有可导出的检测结果。</p>
    <fieldset v-if="rows.length && !job.acceptedId.value" ref="selectionList" :disabled="frozen">
      <legend>本次导出范围（{{ chosen.length }} 份模型结果）</legend>
      <div v-if="rows.length > 1 || hasChanges" class="button-row">
        <button
          v-if="rows.length > 1"
          class="button"
          type="button"
          :disabled="chosen.length === rows.length"
          @click="selectRange('all')"
        >
          全选
        </button>
        <button
          v-if="rows.length > 1"
          class="button"
          type="button"
          :disabled="!chosen.length"
          @click="selectRange('none')"
        >
          清空选择
        </button>
        <button
          v-if="currentImage !== null"
          type="button"
          class="button"
          @click="selectRange('current')"
        >
          只选第 {{ currentImage + 1 }} 张影像
        </button>
        <button v-if="hasChanges" type="button" class="button" @click="locateChange">
          定位到更新项
        </button>
      </div>
      <div v-for="row in rows" :key="`${row.imageId}/${row.modelId}`" class="batch-result">
        <label class="batch-choice"
          ><input v-model="row.enabled" type="checkbox" @change="selectionChanged(row)" />
          <span>
            <span class="batch-choice-name">
              <span>第 {{ row.ordinal + 1 }} 张影像</span>
              <span>{{ row.modelId }}</span>
            </span>
            <strong v-if="row.versionChanged" class="version-change">版本已更新，需重选</strong>
          </span>
        </label>
        <template v-if="row.enabled">
          <label class="field"
            >结果版本
            <select v-model="row.useFormal" @change="changed(row)">
              <option v-if="row.formalRevision" :value="true">
                正式修订 {{ row.formalRevision.slice(0, 8) }}
              </option>
              <option :value="false">未复核原始结果 {{ row.rawVersion.slice(0, 8) }}</option>
            </select>
          </label>
          <details>
            <summary>查看影像与版本编号</summary>
            <p>影像 <ReportIdentifier :value="row.imageId" /></p>
            <p>原始版本 <ReportIdentifier :value="row.rawVersion" /></p>
            <p v-if="row.formalRevision">
              正式修订 <ReportIdentifier :value="row.formalRevision" />
            </p>
          </details>
          <p v-if="row.hasDraft">有未提交草稿，所选版本不包含草稿。</p>
          <RouterLink
            v-if="row.hasDraft && !frozen"
            class="button"
            :to="{
              path: '/review',
              state: { workbenchPosition: position ? { ...position, returnToBatch: true } : null },
              query: {
                patient: task.patient_id,
                task: task.task_id,
                image: row.imageId,
                model: row.modelId,
                raw: row.rawVersion,
              },
            }"
            >去复核此模型</RouterLink
          >
          <div class="batch-advice">
            <slot
              name="advice"
              :source="row.source"
              :selected-id="row.adviceId"
              :disabled="frozen || preparedGeneration !== generation"
              :select="(id: string | null) => setAdvice(row, id)"
            />
            <div v-if="row.adviceId" class="button-row">
              <p>
                包含所选同版本建议<br />
                <ReportIdentifier class="advice-id" :value="row.adviceId" />
              </p>
              <button
                class="button"
                type="button"
                :disabled="frozen || preparedGeneration !== generation"
                @click="removeAdvice(row, $event)"
              >
                移除所选建议
              </button>
            </div>
            <p v-else class="muted">未选择建议</p>
          </div>
        </template>
      </div>
      <label v-if="hasDraft" class="batch-consent"
        ><input v-model="consent" type="checkbox" />
        保留草稿，按上面选择的正式复核或原始结果导出。</label
      >
      <p id="batch-export-scope">{{ submissionSummary }}</p>
      <div class="batch-submit">
        <label class="field"
          ><span id="batch-format-label">导出格式</span
          ><select ref="formatSelect" v-model="format" aria-labelledby="batch-format-label">
            <option value="docx">合并 Word 报告</option>
            <option value="zip">ZIP 报告包</option>
          </select></label
        >
        <button
          class="button button-primary"
          type="button"
          aria-describedby="batch-export-scope"
          :disabled="
            !writable ||
            !chosen.length ||
            preparedGeneration !== generation ||
            (hasDraft && !consent)
          "
          @click="generate"
        >
          <Files :size="16" aria-hidden="true" />
          生成批量报告
        </button>
      </div>
    </fieldset>
    <p
      v-if="
        loaded &&
        !loading &&
        !error &&
        !readNotice &&
        preparedGeneration !== generation &&
        !job.acceptedId.value
      "
    >
      编辑权限已变更，请重新读取版本再导出。上次导出尚未确认时，仍可重试。
    </p>
    <p v-if="job.command.error.value" role="alert">{{ job.command.error.value.message }}</p>
    <template v-if="job.command.uncertain.value">
      <p role="alert">暂时无法确认是否已开始导出。请留在此页，按原来的选择重试。</p>
      <button
        class="button"
        type="button"
        :disabled="!writable || job.command.busy.value"
        @click="retry"
      >
        重试原批量请求
      </button>
    </template>
    <template v-if="job.acceptedId.value">
      <ReportJobStatus
        :report-id="job.acceptedId.value"
        :detail="job.detail.value"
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
        class="button"
        type="button"
        :disabled="disabled || job.checking.value || active"
        @click="reset"
      >
        <FilePlus :size="16" aria-hidden="true" />
        沿用选择，准备另一份
      </button>
    </template>
  </section>
</template>
<style scoped>
.batch-export {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
  padding: var(--space-4);
  margin-top: var(--space-5);
}

.batch-export > .button {
  justify-self: start;
}

.read-progress,
.batch-submit {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.read-count {
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.batch-submit {
  align-items: flex-end;
  gap: var(--space-3);
}

.batch-submit .field {
  width: min(100%, 16rem);
}

.batch-result .field {
  width: min(100%, 28rem);
}

fieldset {
  display: grid;
  min-width: 0;
  gap: var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: var(--space-3);
}

legend {
  max-width: 100%;
  font-weight: 600;
}

.batch-result {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  justify-items: start;
  gap: var(--space-2);
  padding-block: var(--space-3);
  overflow-wrap: anywhere;
}

.batch-result + .batch-result {
  border-top: 1px solid var(--border);
}

.batch-advice {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  max-width: 100%;
}

.batch-advice .advice-id {
  color: var(--text-secondary);
}

.batch-choice,
.batch-consent {
  display: flex;
  justify-self: stretch;
  align-items: center;
  gap: var(--space-2);
  min-height: 44px;
  cursor: pointer;
}

.batch-choice input,
.batch-consent input {
  flex: none;
  width: 18px;
  height: 18px;
}

.batch-choice-name {
  display: flex;
  flex-wrap: wrap;
  column-gap: var(--space-3);
}

.version-change {
  display: block;
  color: var(--text-primary);
}

.batch-result .button {
  white-space: normal;
}
</style>
