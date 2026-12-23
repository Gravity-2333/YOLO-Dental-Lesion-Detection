<script setup lang="ts">
import { ChevronLeft, ChevronRight, RefreshCw, ScanSearch, Square } from '@lucide/vue'
import { computed, reactive, ref, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import type { DetectionApi, TaskDetail } from './detectionApi'
import DetectionSetup from './DetectionSetup.vue'
import DetectionViewer from './DetectionViewer.vue'
import TaskParameterSummary from './TaskParameterSummary.vue'
import ResultInspector from './ResultInspector.vue'
import SaveCaseAction from './SaveCaseAction.vue'
import SavedCasePeek from './SavedCasePeek.vue'
import RedetectPanel from './RedetectPanel.vue'
import { useWorkbenchTasks } from './useWorkbenchTasks'
import { useVisibleSelection } from './useVisibleSelection'
import { isTaskActive } from './taskObserver'
import { partialCaseStatus } from '@/shared/taskCaseStatus'
import { readCaseLocation, type CaseLocation } from '@/features/cases/casesApi'
import CaseAccessNotice from '@/features/cases/CaseAccessNotice.vue'
import type { components } from '@/shared/api/generated/schema'
import type { WorkbenchPosition } from '@/shared/workbenchPosition'

const props = defineProps<{
  api: DetectionApi
  writable: boolean
  externalLocked?: boolean
  generation?: number
  loadPreferences?: (signal?: AbortSignal) => Promise<components['schemas']['SettingsDetail']>
}>()
defineSlots<{
  batchExport?: (props: {
    task: TaskDetail
    position: WorkbenchPosition | null
    disabled: boolean
  }) => unknown
}>()
const state = useWorkbenchTasks(props.api)
const saveLocked = ref(false)
const setupLocked = ref(false)
const redetectLocked = ref(false)
const setupUncertain = ref(false)
const redetectUncertain = ref(false)
const viewing = ref<components['schemas']['ViewingPreferences']>({
  enable_compare: true,
  magnifier_enabled: true,
  show_summary: false,
})
const saveReceipts = reactive(new Map<string, string>())
const statusText: Record<TaskDetail['status'], string> = {
  queued: '等待处理',
  running: '正在执行',
  succeeded: '完成',
  partial: '部分完成',
  failed: '失败',
  cancelled: '已取消后续影像',
  interrupted: '进程中断',
}
const persistenceText: Record<
  NonNullable<TaskDetail['items'][number]>['persistence_status'],
  string
> = {
  not_requested: '尚未保存',
  pending: '等待保存',
  saved: '已保存病例',
  failed: '保存失败，可重试',
}
const selected = state.selected
const item = state.item
const model = state.model
const pendingCase = computed(() => item.value?.image_id && saveReceipts.get(item.value.image_id))
const sourceNumbers = computed(
  () => selected.value?.redetection_source?.item_ordinals.map((ordinal) => ordinal + 1) ?? [],
)
const partialCase = computed(() => (pendingCase.value ? null : partialCaseStatus(item.value)))
const caseRevisions = computed(() =>
  JSON.stringify(
    (item.value?.result_refs?.models ?? []).map((entry) => [entry.model_id, entry.revision_id]),
  ),
)
const recentHeading = ref<HTMLElement | null>(null)
const progressHeading = ref<HTMLElement | null>(null)
const resultHeading = ref<HTMLElement | null>(null)
function goToHeading(heading: HTMLElement | null) {
  heading?.focus({ preventScroll: true })
  heading?.scrollIntoView?.({ block: 'start' })
}
function showRecent() {
  revealTask()
  goToHeading(recentHeading.value)
}
const itemIndex = computed(
  () => selected.value?.items.findIndex((entry) => entry.ordinal === state.ordinal.value) ?? -1,
)
const taskList = useTemplateRef<HTMLUListElement>('taskList')
const imageQueue = useTemplateRef<HTMLDivElement>('imageQueue')
const taskIndex = computed(() =>
  state.tasks.value.findIndex((task) => task.task_id === state.requestedTask.value),
)
const revealTask = useVisibleSelection(taskList, state.requestedTask, taskIndex, state.page)
const returnPage = computed(() => state.position.value?.taskPage)
watch(
  state.page,
  () => {
    if (taskList.value && taskIndex.value < 0) taskList.value.scrollTop = 0
  },
  { flush: 'post' },
)
useVisibleSelection(imageQueue, () => selected.value?.task_id, itemIndex)
const itemError = computed(() => {
  const entry = item.value
  if (!entry?.error_code) return ''
  if (entry.error_code === 'case_save_failed') {
    if (pendingCase.value) return ''
    if (entry.persistence_status === 'saved')
      return '检测结束时自动保存失败，现有模型结果均已保存到病例。'
    if (partialCase.value) return '检测结束时自动保存失败，可补存其余模型。'
    return '推理结果已保留，病例保存失败，可直接重试保存。'
  }
  if (entry.error_code === 'model_inference_failed')
    return entry.result_refs?.models?.length
      ? '部分模型未成功，可查看其余模型的结果。'
      : '所选模型均未完成检测，可重新检测此影像。'
  return '本张处理未完成，请核对状态后重新提交新检测任务。'
})
const caseId = computed(() => pendingCase.value ?? item.value?.result_refs?.case_id ?? null)
const caseLocation = ref<CaseLocation | 'checking'>('active')
const caseCheck = ref(0)
watch(
  [caseId, () => props.generation, caseCheck],
  async ([id], _, onCleanup) => {
    caseLocation.value = id ? 'checking' : 'active'
    if (!id) return
    const controller = new AbortController()
    onCleanup(() => controller.abort())
    const location = await readCaseLocation(props.api, id, controller.signal)
    if (!controller.signal.aborted) caseLocation.value = location
  },
  { immediate: true, flush: 'sync' },
)
function caseRecycled() {
  if (caseId.value) caseCheck.value++
  state.refresh()
}
const selectLocked = computed(
  () =>
    saveLocked.value ||
    setupLocked.value ||
    redetectLocked.value ||
    state.cancelling.value ||
    props.externalLocked === true,
)
const listLocked = computed(
  () =>
    saveLocked.value ||
    state.cancelling.value ||
    props.externalLocked === true ||
    (setupLocked.value && !setupUncertain.value) ||
    (redetectLocked.value && !redetectUncertain.value),
)
function browseTasks(page = state.page.value) {
  return state.load(page, () => !selectLocked.value)
}
async function returnToTaskPage() {
  if (!returnPage.value || listLocked.value || state.loading.value) return
  const id = state.requestedTask.value
  await browseTasks(returnPage.value)
  if (state.requestedTask.value === id && !state.listError.value) showRecent()
}
function openTask(taskId: string) {
  if (selectLocked.value) return
  if (taskId !== state.requestedTask.value) return state.select(taskId)
  if (state.checking.value) return
  if (state.detailError.value) return state.refresh()
  goToHeading(item.value ? resultHeading.value : progressHeading.value)
}
function retryFromReader() {
  resultHeading.value?.focus({ preventScroll: true })
  state.refresh()
}
watch(selected, (task, previous) => {
  if (task?.task_id !== previous?.task_id) saveReceipts.clear()
  for (const entry of task?.items ?? []) {
    if (entry.image_id && entry.persistence_status === 'saved' && entry.result_refs?.case_id)
      saveReceipts.delete(entry.image_id)
  }
})
function saved(value: string) {
  if (item.value?.image_id) saveReceipts.set(item.value.image_id, value)
  state.refresh()
}
function saveStatus(entry: TaskDetail['items'][number]) {
  if (entry === item.value && caseLocation.value === 'trashed') return '病例在回收站'
  if (entry.image_id && saveReceipts.has(entry.image_id)) return '已保存，待核对任务状态'
  if (entry.persistence_status === 'failed' && !entry.result_refs?.models?.length)
    return '没有可保存的结果'
  return partialCaseStatus(entry)?.label ?? persistenceText[entry.persistence_status]
}
function showImage() {
  goToHeading(resultHeading.value)
}
let returnToResult = state.returnToResult
watch(
  () => selected.value?.task_id,
  (id) => {
    if (returnToResult && id === returnToResult) {
      returnToResult = undefined
      showImage()
    }
  },
  { flush: 'post' },
)
function stepImage(direction: -1 | 1) {
  const next = selected.value?.items[itemIndex.value + direction]
  if (next && !selectLocked.value) state.ordinal.value = next.ordinal
}
</script>

<template>
  <div class="page-heading">
    <h1>检测工作台</h1>
    <div class="button-row jump-actions">
      <button class="button jump-recent" type="button" @click="showRecent">最近任务</button>
      <button v-if="item && selected" class="button" type="button" @click="showImage">
        <ScanSearch :size="16" aria-hidden="true" />跳到影像结果
      </button>
    </div>
  </div>
  <div class="task-desk">
    <DetectionSetup
      :api="api"
      :writable="writable"
      :active="state.active.value"
      :disabled="saveLocked || redetectLocked || state.cancelling.value || externalLocked === true"
      :load-preferences="loadPreferences"
      @accepted="state.accepted"
      @lock="setupLocked = $event"
      @uncertain="setupUncertain = $event"
      @preferences="viewing = { ...$event.viewing }"
    />
    <section class="task-panel recent-tasks" aria-label="最近检测任务">
      <div class="panel-heading">
        <h2 ref="recentHeading" tabindex="-1">最近任务</h2>
        <button
          class="button"
          type="button"
          :disabled="state.loading.value || listLocked"
          @click="browseTasks()"
        >
          <RefreshCw :size="16" aria-hidden="true" />
          刷新任务列表
        </button>
      </div>
      <p v-if="state.loading.value" role="status">
        正在读取第 {{ state.requestedPage.value }} 页任务…
      </p>
      <div v-if="state.backgroundId.value" class="button-row">
        <span role="status">{{
          state.backgroundError.value ? '后台任务状态暂未确认。' : '另有检测任务正在执行。'
        }}</span>
        <button
          v-if="state.backgroundError.value"
          class="button"
          type="button"
          @click="state.retryBackground"
        >
          重新查询后台状态
        </button>
        <button
          class="button"
          type="button"
          :disabled="selectLocked"
          @click="state.select(state.backgroundId.value)"
        >
          查看该任务
        </button>
      </div>
      <p v-if="state.checking.value && !selected" role="status">正在查询任务状态…</p>
      <div
        v-if="state.requestedTask.value && taskIndex < 0 && state.tasks.value.length"
        class="off-page"
      >
        <span>当前任务不在本页</span>
        <button
          v-if="returnPage"
          type="button"
          class="button"
          :disabled="state.loading.value || listLocked"
          @click="returnToTaskPage"
        >
          回到第 {{ returnPage }} 页
        </button>
      </div>
      <p
        v-if="!state.loading.value && !state.listError.value && !state.tasks.value.length"
        class="muted"
      >
        暂无检测任务。提交后后台继续执行，离开页面不会取消。
      </p>
      <ul ref="taskList" class="task-list">
        <li v-for="task in state.tasks.value" :key="task.task_id">
          <button
            class="button task-button"
            type="button"
            :aria-pressed="state.requestedTask.value === task.task_id"
            :disabled="selectLocked"
            @click="openTask(task.task_id)"
          >
            <span class="task-line">
              <time :datetime="task.created_at">{{
                new Date(task.created_at).toLocaleString()
              }}</time>
              <strong>{{ statusText[task.status] }}</strong>
            </span>
            <span class="task-meta"
              ><span>患者</span
              ><span
                >{{ task.patient_id.slice(0, 16) }}<wbr />{{ task.patient_id.slice(16) }}</span
              ></span
            >
            <span class="task-meta"
              ><span>任务</span
              ><span>{{ task.task_id.slice(0, 16) }}<wbr />{{ task.task_id.slice(16) }}</span></span
            >
            <span class="task-line">
              <span>{{ task.items.length }} 张影像</span>
              <template v-if="state.requestedTask.value === task.task_id">
                <span v-if="state.checking.value">正在查询…</span>
                <span v-else-if="state.detailError.value">状态未更新 · 重试查询</span>
                <span v-else>已选中 · {{ item ? '查看影像' : '查看任务' }}</span>
              </template>
            </span>
          </button>
        </li>
      </ul>
      <div class="button-row pagination">
        <button
          class="button"
          type="button"
          :disabled="state.page.value === 1 || state.loading.value || listLocked"
          @click="browseTasks(state.page.value - 1)"
        >
          <ChevronLeft :size="16" aria-hidden="true" /> 上一页</button
        ><span>第 {{ state.page.value }} 页 · {{ state.total.value }} 个任务</span
        ><button
          class="button"
          type="button"
          :disabled="
            state.page.value * 20 >= state.total.value || state.loading.value || listLocked
          "
          @click="browseTasks(state.page.value + 1)"
        >
          <ChevronRight :size="16" aria-hidden="true" />
          下一页
        </button>
      </div>
      <div v-if="state.listError.value" class="task-read-error" role="alert">
        <span
          >第 {{ state.requestedPage.value }} 页任务列表读取失败。{{
            state.listError.value.message
          }}</span
        >
        <button
          class="button"
          type="button"
          :disabled="state.loading.value || listLocked"
          @click="browseTasks(state.requestedPage.value)"
        >
          <RefreshCw :size="16" aria-hidden="true" />重试第 {{ state.requestedPage.value }} 页
        </button>
      </div>
    </section>
  </div>
  <div v-if="state.detailError.value" class="task-read-error task-detail-error" role="alert">
    <span>
      任务 {{ state.requestedTask.value }} 的最新状态未能确认。{{ state.detailError.value.message }}
      {{ selected ? '下方保留上次读取的结果。' : '' }}
    </span>
    <button
      class="button"
      type="button"
      :disabled="state.checking.value || selectLocked"
      @click="state.refresh"
    >
      <RefreshCw :size="16" aria-hidden="true" />重试此任务
    </button>
  </div>
  <section v-if="selected" class="panel task-panel" aria-label="当前任务与影像队列">
    <h2 ref="progressHeading" class="task-progress" aria-live="polite" tabindex="-1">
      {{ statusText[selected.status] }} ·
      {{
        selected.items.filter((entry) => entry.status !== 'queued' && entry.status !== 'running')
          .length
      }}
      / {{ selected.items.length }} 张已结束
    </h2>
    <dl class="task-facts">
      <div>
        <dt>患者编号</dt>
        <dd>{{ selected.patient_id }}</dd>
      </div>
      <div>
        <dt>任务编号</dt>
        <dd>{{ selected.task_id }}</dd>
      </div>
      <div>
        <dt>运行设备</dt>
        <dd>{{ selected.resolved_device ?? '待分配' }}</dd>
      </div>
    </dl>
    <p v-if="selected.redetection_source" class="task-identity">
      重新检测来源：任务 {{ selected.redetection_source.task_id }} ·
      {{ selected.redetection_source.item_ordinals.length }}
      张原始影像。本任务的结果与来源复核相互独立。
    </p>
    <p v-if="selected.device_notice" class="muted">GPU不可用，本次按自动设备策略使用CPU。</p>
    <div class="button-row">
      <button
        class="button"
        type="button"
        :disabled="state.checking.value || state.cancelling.value"
        @click="state.refresh"
      >
        <RefreshCw :size="16" aria-hidden="true" />查询最新状态
      </button>
      <button
        v-if="isTaskActive(selected)"
        class="button"
        type="button"
        :disabled="!writable || selectLocked || selected.cancel_requested"
        @click="state.cancel"
      >
        <Square :size="16" aria-hidden="true" />
        取消后续影像
      </button>
      <span v-if="selected.cancel_requested" role="status" class="muted">
        {{
          isTaskActive(selected)
            ? '已请求取消。如有影像正在推理，将等待其安全结束。'
            : '已请求取消，任务已结束。'
        }}
      </span>
    </div>
    <p v-if="state.checking.value" role="status">正在查询任务状态…</p>
    <div ref="imageQueue" class="image-queue" role="group" aria-label="选择任务影像">
      <button
        v-for="entry in selected.items"
        :key="entry.ordinal"
        class="button"
        type="button"
        :aria-pressed="state.ordinal.value === entry.ordinal"
        :disabled="selectLocked"
        @click="state.ordinal.value = entry.ordinal"
      >
        影像 {{ entry.ordinal + 1 }} ·
        {{ entry.status === 'cancelled' ? '已取消' : statusText[entry.status] }} ·
        {{ saveStatus(entry) }}
        <span v-if="sourceNumbers[entry.ordinal]" class="muted"
          >来源影像 {{ sourceNumbers[entry.ordinal] }}</span
        >
      </button>
    </div>
    <p v-if="itemError" class="muted">{{ itemError }}</p>
    <div class="button-row">
      <label v-if="item?.result_refs?.models?.length"
        >查看模型<select v-model="state.modelId.value" :disabled="selectLocked">
          <option
            v-for="entry in item?.result_refs?.models ?? []"
            :key="entry.model_id"
            :value="entry.model_id"
          >
            {{ entry.model_id
            }}{{ partialCase ? (entry.revision_id ? ' · 已保存' : ' · 未保存') : '' }}
          </option>
        </select></label
      >
      <button v-if="item?.image_id" type="button" class="button" @click="showImage">
        <ScanSearch :size="16" aria-hidden="true" />查看所选影像
      </button>
      <SaveCaseAction
        v-if="item?.image_id && model"
        :key="`${selected.task_id}/${item.image_id}`"
        :api="api"
        :writable="writable && !externalLocked && !setupLocked && !redetectLocked"
        :task-id="selected.task_id"
        :image-id="item.image_id"
        :model-id="model.model_id"
        :already-saved="caseId !== null"
        :restricted="caseLocation !== 'active'"
        :image-number="item.ordinal + 1"
        :remaining-models="partialCase?.remainingModels ?? []"
        :pending-readback="!!pendingCase"
        :checking="state.checking.value"
        @refresh="state.refresh"
        @saved="saved"
        @recycled="caseRecycled"
        @lock="saveLocked = $event"
      />
    </div>
    <CaseAccessNotice
      v-if="caseId"
      :case-id="caseId"
      :location="caseLocation"
      :disabled="setupLocked || redetectLocked || state.cancelling.value || externalLocked === true"
      @recheck="caseCheck++"
    />
    <SavedCasePeek
      v-if="caseId"
      :key="caseId"
      :api="api"
      :case-id="caseId"
      :revisions="caseRevisions"
    />
    <RedetectPanel
      :key="selected.task_id"
      :api="api"
      :compare-enabled="viewing.enable_compare"
      :task="selected"
      :ordinal="state.ordinal.value"
      :writable="writable"
      :active="state.active.value"
      :disabled="saveLocked || setupLocked || state.cancelling.value || externalLocked === true"
      :generation="generation ?? 0"
      @lock="redetectLocked = $event"
      @uncertain="redetectUncertain = $event"
      @accepted="state.accepted"
    />
  </section>
  <slot
    v-if="selected"
    name="batchExport"
    :task="selected"
    :position="state.position.value"
    :disabled="saveLocked || setupLocked || redetectLocked || state.cancelling.value"
  />
  <TaskParameterSummary v-if="selected" :task="selected" :defaults="viewing" />
  <div v-if="item && selected" class="image-navigation">
    <div class="reading-heading">
      <h2 ref="resultHeading" tabindex="-1">影像结果</h2>
      <span class="reading-patient">患者 {{ selected.patient_id }}</span>
      <button type="button" class="button" @click="showRecent">返回任务列表</button>
    </div>
    <div v-if="state.detailError.value || state.checking.value" class="reading-notice">
      <span role="status">{{
        state.checking.value
          ? '正在查询任务状态，当前显示上次读取的结果。'
          : '任务状态未能更新，当前显示上次读取的结果。'
      }}</span>
      <button
        v-if="state.detailError.value"
        type="button"
        class="button"
        :disabled="selectLocked || state.checking.value"
        @click="retryFromReader"
      >
        <RefreshCw :size="16" aria-hidden="true" />重试查询
      </button>
    </div>
    <div v-if="selected.items.length > 1" class="button-row" role="group" aria-label="切换结果影像">
      <button
        class="button"
        type="button"
        :disabled="selectLocked || itemIndex <= 0"
        @click="stepImage(-1)"
      >
        <ChevronLeft :size="16" aria-hidden="true" />上一张
      </button>
      <span role="status"
        >第 {{ itemIndex + 1 }} / {{ selected.items.length }} 张
        <span v-if="sourceNumbers[item.ordinal]" class="image-source muted"
          >来源影像 {{ sourceNumbers[item.ordinal] }}</span
        >
      </span>
      <button
        class="button"
        type="button"
        :disabled="selectLocked || itemIndex >= selected.items.length - 1"
        @click="stepImage(1)"
      >
        下一张<ChevronRight :size="16" aria-hidden="true" />
      </button>
    </div>
    <span v-else-if="sourceNumbers[item.ordinal]" class="muted"
      >来源影像 {{ sourceNumbers[item.ordinal] }}</span
    >
    <label v-if="(item.result_refs?.models?.length ?? 0) > 1" class="result-model">
      结果模型
      <select v-model="state.modelId.value" :disabled="selectLocked">
        <option
          v-for="entry in item.result_refs?.models"
          :key="entry.model_id"
          :value="entry.model_id"
        >
          {{ entry.model_id }}
        </option>
      </select>
    </label>
    <span v-else class="result-model muted" role="status">
      <template v-if="model">
        <template
          v-if="state.preferredModelId.value && state.preferredModelId.value !== model.model_id"
        >
          本张没有 {{ state.preferredModelId.value }} 的结果。
        </template>
        当前查看 {{ model.model_id }}
      </template>
      <template v-else-if="item.status === 'cancelled'">本张已取消，未执行检测。</template>
      <template v-else>本张{{ statusText[item.status] }}，暂无模型结果。</template>
    </span>
    <RouterLink
      v-if="item.image_id && model && !selectLocked"
      class="button button-primary"
      :to="{
        path: '/review',
        query: {
          patient: selected.patient_id,
          task: selected.task_id,
          image: item.image_id,
          model: model.model_id,
          raw: model.raw_version,
        },
        state: { workbenchPosition: state.position.value },
      }"
      ><ScanSearch :size="16" aria-hidden="true" />{{
        caseLocation === 'active' ? '复核此模型' : '查看复核（只读）'
      }}</RouterLink
    >
  </div>
  <div class="workbench-content">
    <DetectionViewer
      :api="api"
      :task-id="selected?.task_id ?? null"
      :item="item"
      :model="model"
      :model-order="selected?.model_ids ?? []"
      :defaults="viewing"
    /><ResultInspector
      :api="api"
      :task-id="selected?.task_id ?? null"
      :image-id="item?.image_id ?? null"
      :image-number="item ? item.ordinal + 1 : null"
      :model="model"
      :generation="generation"
    />
  </div>
</template>

<style scoped>
.task-desk {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-5);
  align-items: start;
}

.task-panel {
  margin-top: var(--space-5);
  padding: var(--space-4);
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
}

.recent-tasks {
  margin-top: 0;
  padding: 0;
  gap: var(--space-2);
  min-width: 0;
}

.recent-tasks .panel-heading {
  padding: 0 0 var(--space-2);
  flex-wrap: wrap;
}

.recent-tasks h2 {
  scroll-margin-top: var(--space-4);
}

.off-page,
.reading-notice {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: var(--space-2);
  background: var(--notice-bg);
  padding: var(--space-2) var(--space-3);
}

.off-page {
  font-size: 14px;
}

.reading-notice span {
  flex: 1 1 12rem;
}

.pagination {
  justify-content: space-between;
  font-size: 14px;
}

.panel-heading .button,
.jump-actions .button,
.reading-heading .button {
  color: var(--accent);
  background: transparent;
  border-color: transparent;
  padding-inline: var(--space-2);
}

@media (width >= 1180px) {
  .task-desk {
    grid-template-columns: minmax(0, 1fr) clamp(356px, 29vw, 430px);
    gap: var(--space-6);
  }

  .jump-recent {
    display: none;
  }
}

.task-read-error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3);
  background: var(--surface-muted);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  overflow-wrap: anywhere;
}

.task-detail-error {
  margin-top: var(--space-4);
}

.task-list {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  list-style: none;
  padding: 0;
  margin: 0;
  max-height: clamp(290px, 52vh, 540px);
  overflow: auto;
}

.task-button {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  width: 100%;
  border: 0;
  border-bottom: 1px solid var(--border);
  border-radius: 0;
  background: transparent;
  padding: var(--space-3);
  gap: var(--space-1);
  font-variant-numeric: tabular-nums;
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
}

.task-button:focus-visible {
  outline-offset: -3px;
}

.task-button[aria-pressed='true'] {
  box-shadow: inset 3px 0 var(--accent);
}

.task-line {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: var(--space-1);
}

.task-meta {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-2);
  color: var(--text-secondary);
  font-weight: 400;
}

.task-meta > span:first-child {
  color: var(--text-muted);
}

.button[aria-pressed='true'] {
  background: var(--accent-soft);
  color: var(--accent);
}

.task-progress {
  font-size: 18px;
  scroll-margin-top: var(--space-4);
}

.task-facts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-8);
  margin: 0;
  font-size: 14px;
  overflow-wrap: anywhere;
}

.task-facts dt {
  color: var(--text-muted);
}

.task-facts dd {
  margin: 0;
  font-variant-numeric: tabular-nums;
}

.task-identity {
  overflow-wrap: anywhere;
  font-size: 14px;
}

.image-queue {
  display: flex;
  gap: var(--space-2);
  overflow: auto;
  max-height: 180px;
  padding-block: var(--space-2);
}

.image-queue button {
  flex: none;
}

.image-queue button:has(.muted) {
  display: grid;
  gap: var(--space-1);
}

.image-source {
  display: block;
}

.image-navigation {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
  margin-top: var(--space-5);
}

.reading-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  flex-basis: 100%;
}

.reading-heading .button {
  margin-left: auto;
}

.reading-patient,
.reading-notice {
  font-size: 14px;
  color: var(--text-secondary);
  overflow-wrap: anywhere;
}

.reading-notice {
  flex-basis: 100%;
}

.image-navigation h2 {
  font-size: 18px;
  scroll-margin-top: var(--space-5);
}

.result-model {
  min-width: 0;
  overflow-wrap: anywhere;
}

label.result-model {
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: var(--space-2);
}

.workbench-content {
  display: grid;
  grid-template-columns: minmax(0, 1fr) clamp(340px, 28vw, 440px);
  gap: var(--space-5);
  margin-top: var(--space-5);
  align-items: start;
}

.image-navigation + .workbench-content {
  margin-top: var(--space-3);
}

select {
  min-height: 44px;
  max-width: 100%;
  min-width: 0;
  padding: var(--space-2);
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-primary);
  border-radius: var(--radius-md);
}

label {
  display: grid;
  gap: var(--space-1);
  font-size: 14px;
  max-width: 100%;
}

@media (width <= 1100px) {
  .workbench-content {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (width <= 600px) {
  .pagination {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    text-align: center;
  }

  .pagination > span {
    grid-column: 1 / -1;
    grid-row: 1;
  }

  .image-queue {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
  }

  .image-queue button {
    justify-content: start;
    text-align: start;
  }

  .image-navigation {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: var(--space-2);
  }

  .reading-heading {
    grid-column: 1 / -1;
    justify-content: space-between;
  }

  .reading-patient {
    order: 1;
    flex-basis: 100%;
  }

  .reading-notice {
    grid-column: 1 / -1;
  }

  .image-navigation > .button {
    grid-column: 1 / -1;
    grid-row: auto;
  }

  .result-model {
    grid-column: 1 / -1;
  }

  .image-navigation .button-row {
    grid-column: 1 / -1;
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    gap: var(--space-1);
    text-align: center;
  }

  .image-navigation .button-row .button {
    padding-inline: var(--space-2);
  }
}
</style>
