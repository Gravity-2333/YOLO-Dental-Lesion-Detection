<script setup lang="ts">
import { Eye, RefreshCw } from '@lucide/vue'
import HistoryPager from './HistoryPager.vue'
import HistoryRecycleActions from './HistoryRecycleActions.vue'
import HistoryBatchActions from './HistoryBatchActions.vue'
import { useHistoryRecycleGuard } from './useHistoryRecycleGuard'
import { onScopeDispose, ref, shallowRef, watch } from 'vue'
import { useHistoryPages, type HistoryReadMode } from './useHistoryPages'
import CasePatientFilter from './CasePatientFilter.vue'
import { createCasesApi, type Patient } from './casesApi'
import TaskHistoryDetail from './TaskHistoryDetail.vue'
import { taskStatuses as status } from './taskHistoryLabels'
import type { ApiClient } from '@/shared/api/client'
import { createRequestScope } from '@/shared/api/requestScope'
import { readAvailablePage } from '@/shared/api/pagination'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import {
  canKeepHistorySnapshot,
  createTaskHistoryApi,
  historyReadMessage,
  type HistoryTask,
} from './taskHistoryApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  generation: number
  writable?: boolean
}>()
const recycle = useHistoryRecycleGuard(props.client, () => void load())
const api = createTaskHistoryApi(props.client)
const patientsApi = createCasesApi(props.client)
const patient = shallowRef<Patient | null>(null)
const { page, pages, total, requestedPage, resetPages, acceptPage, revealPage } = useHistoryPages(
  recycle.trashed,
)
function filterPatient(value: Patient | null) {
  if (recycle.locked.value) return
  const samePatient = patient.value?.patient_id === value?.patient_id
  patient.value = value
  if (!samePatient) {
    resetPages()
    void load()
  }
}
const opened = ref(false),
  loading = ref(false),
  detailLoading = ref(false),
  detailReady = ref(false)
const items = shallowRef<HistoryTask[]>([]),
  expandedId = ref('')
const error = shallowRef<ApiFailure | null>(null),
  detailError = shallowRef<ApiFailure | null>(null)
const listScope = createRequestScope(),
  detailScope = createRequestScope()
let refreshAfterUnlock = false
function clearDetail(keepSelection = false) {
  detailScope.dispose()
  if (!keepSelection) expandedId.value = ''
  detailLoading.value = false
  detailReady.value = false
  detailError.value = null
}
async function load(target = page.value, mode: HistoryReadMode = 'replace') {
  if (recycle.locked.value) return
  const origin = document.activeElement
  const previousPage = page.value
  const retrying = !!error.value
  refreshAfterUnlock = false
  recycle.notice.value = ''
  recycle.selectedId.value = ''
  if (mode === 'replace') {
    clearDetail()
    items.value = []
    total.value = null
  }
  const ticket = listScope.begin()
  loading.value = true
  requestedPage.value = target
  error.value = null
  try {
    const result = ticket.accept(
      await readAvailablePage(target, ticket.signal, (current, signal) =>
        api.list(current, signal, patient.value?.patient_id, recycle.trashed.value),
      ),
    )
    acceptPage(result)
    items.value = result.items
    if (result.items.some((item) => item.task_id === expandedId.value)) {
      detailScope.dispose()
      detailLoading.value = false
      detailReady.value = true
      detailError.value = null
    } else clearDetail()
  } catch (cause) {
    if (!ticket.isCurrent()) return
    error.value = asApiFailure(cause)
    if (!canKeepHistorySnapshot(error.value)) {
      clearDetail()
      items.value = []
      total.value = null
    }
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
  if (mode === 'browse' && (error.value || retrying || previousPage !== page.value))
    await revealPage(origin, ticket.isCurrent)
}
async function open(task: HistoryTask) {
  if (loading.value || recycle.locked.value) return
  const ticket = detailScope.begin()
  if (expandedId.value !== task.task_id) detailReady.value = false
  expandedId.value = task.task_id
  detailLoading.value = true
  detailError.value = null
  try {
    const result = ticket.accept(await api.detail(task, ticket.signal))
    items.value = items.value.map((item) => (item.task_id === result.task_id ? result : item))
    detailReady.value = true
  } catch (cause) {
    if (!ticket.isCurrent()) return
    detailError.value = asApiFailure(cause)
    if (!canKeepHistorySnapshot(detailError.value)) detailReady.value = false
  } finally {
    if (ticket.isCurrent()) detailLoading.value = false
  }
}
function toggleRecycleList() {
  if (recycle.locked.value) return
  recycle.trashed.value = !recycle.trashed.value
  void load()
}
function toggle() {
  if (recycle.locked.value) return
  opened.value = !opened.value
  if (opened.value) void load()
  else {
    listScope.dispose()
    clearDetail()
  }
}
watch(
  () => props.generation,
  () => {
    if (recycle.locked.value) {
      refreshAfterUnlock = true
      listScope.dispose()
      detailScope.dispose()
      loading.value = false
      detailLoading.value = false
      return
    }
    listScope.dispose()
    clearDetail(true)
    loading.value = false
    items.value = []
    total.value = null
    if (opened.value) void load(page.value, 'refresh')
  },
)
watch(recycle.locked, (locked) => {
  if (!locked && refreshAfterUnlock && opened.value) void load()
})
onScopeDispose(() => {
  listScope.dispose()
  detailScope.dispose()
})
</script>
<template>
  <section class="panel history-panel" aria-label="检测任务历史">
    <div class="history-toolbar">
      <h2>检测任务历史</h2>
      <button
        class="button"
        type="button"
        :aria-expanded="opened"
        :disabled="recycle.locked.value"
        @click="toggle"
      >
        {{ opened ? '收起任务历史' : '查看任务历史' }}
      </button>
    </div>
    <template v-if="opened">
      <p class="muted">包含尚未保存为病例的任务。可按患者筛选，再展开某次任务查看影像。</p>
      <CasePatientFilter
        :generation="generation"
        :api="patientsApi"
        :selected="patient"
        :disabled="recycle.locked.value"
        subject="任务"
        @select="filterPatient"
      />
      <HistoryBatchActions
        :key="`${patient?.patient_id ?? ''}:${recycle.trashed.value}`"
        :api="recycle.api"
        kind="task"
        :patient="patient?.patient_id ?? ''"
        :trashed="!recycle.trashed.value"
        :writable="!!writable && !recycle.singleLocked.value"
        :preview-disabled="loading || !!error"
        @lock="recycle.batchLocked.value = $event"
        @changed="recycle.changed"
      >
        <button
          class="button"
          type="button"
          :disabled="recycle.locked.value"
          @click="toggleRecycleList"
        >
          {{ recycle.trashed.value ? '返回正常任务历史' : '查看任务历史回收站' }}
        </button>
      </HistoryBatchActions>
      <p v-if="recycle.notice.value" role="status">{{ recycle.notice.value }}</p>
      <p v-if="loading" role="status">正在读取第 {{ requestedPage }} 页任务历史…</p>
      <div v-if="error" class="history-toolbar history-alert" role="alert">
        <span>
          第 {{ requestedPage }} 页读取失败。{{ historyReadMessage(error) }}
          <template v-if="page !== requestedPage && total !== null"
            >仍显示第 {{ page }} 页的记录。</template
          >
          <template v-else-if="items.length">当前保留上次读取的列表。</template>
        </span>
        <button
          ref="retryButton"
          class="button"
          type="button"
          :disabled="recycle.locked.value"
          @click="load(requestedPage, 'browse')"
        >
          <RefreshCw :size="16" aria-hidden="true" />重试任务历史
        </button>
        <button
          v-if="page !== requestedPage"
          class="button"
          type="button"
          :disabled="recycle.locked.value"
          @click="load(page, 'browse')"
        >
          返回第 {{ page }} 页
        </button>
      </div>
      <p v-if="items.length" ref="resultStart" class="history-page muted" tabindex="-1">
        {{ recycle.trashed.value ? '任务历史回收站' : '任务历史' }} · 第 {{ page }} / {{ pages }} 页
        · 共 {{ total }} 个任务
      </p>
      <ul v-if="items.length">
        <li v-for="task in items" :key="task.task_id">
          <p>
            {{ new Date(task.created_at).toLocaleString() }} · {{ status[task.status] }} ·
            {{ task.items.length }} 张
          </p>
          <p>患者 {{ task.patient_id }} · 任务 {{ task.task_id }}</p>
          <div class="history-toolbar">
            <button
              class="button"
              type="button"
              :aria-expanded="expandedId === task.task_id"
              :aria-controls="`history-detail-${task.task_id}`"
              :disabled="loading || recycle.locked.value"
              @click="expandedId === task.task_id ? clearDetail() : open(task)"
            >
              <Eye :size="16" aria-hidden="true" />{{
                expandedId === task.task_id ? '收起任务详情' : '查看任务详情'
              }}
            </button>
            <button
              v-if="!['queued', 'running'].includes(task.status)"
              class="button"
              type="button"
              :disabled="loading || recycle.locked.value"
              :aria-expanded="recycle.selectedId.value === task.task_id"
              @click="recycle.toggleRecord(task.task_id)"
            >
              {{ recycle.selectedId.value === task.task_id ? '收起回收操作' : '管理历史回收状态' }}
            </button>
          </div>
          <HistoryRecycleActions
            v-if="recycle.selectedId.value === task.task_id"
            :key="task.task_id"
            :api="recycle.api"
            kind="task"
            :resource-id="task.task_id"
            :listed-as-trashed="recycle.trashed.value"
            :record-label="`任务 ${task.task_id}`"
            :writable="!!writable && !recycle.batchLocked.value"
            @lock="recycle.singleLocked.value = $event"
            @changed="recycle.changed"
          />
          <TaskHistoryDetail
            v-if="expandedId === task.task_id"
            :id="`history-detail-${task.task_id}`"
            :task="task"
            :loading="detailLoading"
            :ready="detailReady"
            :error="detailError"
            :disabled="loading || recycle.locked.value"
            @refresh="open(task)"
          />
        </li>
      </ul>
      <p v-else-if="!loading && !error" ref="resultStart" tabindex="-1">
        {{ recycle.trashed.value ? '回收站中暂无符合条件的任务。' : '当前页暂无任务。' }}
      </p>
      <HistoryPager
        kind="task"
        :page="page"
        :pages="pages"
        :total="total"
        :requested-page="requestedPage"
        :failed="!!error"
        :disabled="loading || recycle.locked.value"
        @browse="load($event, 'browse')"
      />
    </template>
  </section>
</template>
<style scoped>
.history-panel {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-5);
  margin-top: var(--space-5);
  overflow-wrap: anywhere;
}

.history-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}

.history-page,
.history-alert {
  scroll-margin-top: var(--space-4);
}

.history-alert {
  padding: var(--space-3);
  color: var(--notice-text);
  background: var(--notice-bg);
  border: 1px solid var(--notice-border);
  border-radius: var(--radius-md);
}

ul {
  list-style: none;
  margin: 0;
  padding: 0;
}

li {
  padding-block: var(--space-3);
  border-bottom: 1px solid var(--border);
}

li > .history-toolbar {
  margin-top: var(--space-2);
}
</style>
