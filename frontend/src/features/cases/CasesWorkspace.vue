<script setup lang="ts">
import {
  ArrowUp,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  FolderOpen,
  RefreshCw,
  ScanLine,
  Trash2,
} from '@lucide/vue'
import { computed, nextTick, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { RouterLink, onBeforeRouteLeave, useRouter } from 'vue-router'
import {
  createCasesApi,
  type CaseLifecycleState,
  type CaseSummary,
  type CaseDetail,
  type Patient,
  type CaseSearch,
} from './casesApi'
import CaseSearchFilters from './CaseSearchFilters.vue'
import CaseRecycleActions from './CaseRecycleActions.vue'
import CaseSnapshot from './CaseSnapshot.vue'
import CasePatientFilter from './CasePatientFilter.vue'
import CasePatientEditor from './CasePatientEditor.vue'
import type { ApiClient } from '@/shared/api/client'
import { createRequestScope } from '@/shared/api/requestScope'
import { readAvailablePage } from '@/shared/api/pagination'
import {
  asApiFailure,
  canKeepReadSnapshot,
  readFailureMessage,
  type ApiFailure,
} from '@/shared/api/errors'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  generation: number
  writable?: boolean
}>()
const api = createCasesApi(props.client)
const linkedCase = useRouter().options.history.state.recycledCaseId
let requestedCase =
  typeof linkedCase === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(linkedCase)
    ? linkedCase
    : ''
const trashed = ref(!!requestedCase),
  recycleLocked = ref(false),
  patientLocked = ref(false)
const selectedLocation = ref<CaseLifecycleState['state'] | null>(null)
const operationLocked = computed(() => recycleLocked.value || patientLocked.value)
onBeforeRouteLeave(() => !operationLocked.value)
function warnUnload(event: BeforeUnloadEvent) {
  if (operationLocked.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
window.addEventListener('beforeunload', warnUnload)
const patient = shallowRef<Patient | null>(null)
const profileOpen = ref(false)
const applied = shallowRef<CaseSearch>({ keyword: requestedCase, filters: {} })
const filtered = computed(
  () => !!applied.value.keyword || Object.values(applied.value.filters).some(Boolean),
)
const page = ref(1),
  requestedPage = ref(1),
  total = ref<number | null>(null),
  loading = ref(false),
  detailLoading = ref(false)
const items = shallowRef<CaseSummary[]>([]),
  selected = shallowRef<CaseSummary | null>(null)
const detail = shallowRef<CaseDetail | null>(null)
const filters = ref<InstanceType<typeof CaseSearchFilters> | null>(null)
const results = ref<HTMLElement | null>(null)
const listFailure = ref<HTMLElement | null>(null)
const detailHeading = ref<HTMLElement | null>(null)
const notice = shallowRef<{ id: string; title: string; trashed: boolean } | null>(null)
const noticeElement = ref<HTMLElement | null>(null)
const error = shallowRef<ApiFailure | null>(null),
  detailError = shallowRef<ApiFailure | null>(null)
const listScope = createRequestScope(),
  detailScope = createRequestScope()
const pages = computed(() => Math.max(1, Math.ceil((total.value ?? 0) / 20)))
const listPending = computed(() => loading.value || !!error.value)
const detailPending = computed(
  () => listPending.value || detailLoading.value || !!detailError.value,
)
let refreshAfterUnlock = false
function close() {
  selectedLocation.value = null
  detailScope.dispose()
  selected.value = null
  detail.value = null
  detailError.value = null
  detailLoading.value = false
}
function clearList() {
  items.value = []
  total.value = null
}
async function returnToList() {
  if (operationLocked.value || !selected.value) return
  const id = selected.value.case_id
  close()
  await nextTick()
  focusListItem(id)
}
function focusListItem(id: string) {
  const row = document.getElementById(`case-open-${id}`)
  const target =
    row && !row.matches(':disabled') ? row : document.getElementById('case-list-heading')
  target?.focus({ preventScroll: true })
  target?.scrollIntoView?.({ block: 'nearest' })
}
function revealPage() {
  const start = listFailure.value ?? results.value
  if (!start) return
  const target = start.querySelector('button') ?? start
  target.focus({ preventScroll: true })
  start.scrollIntoView?.({ block: 'start' })
}
async function load(target = requestedPage.value, fromPager = false) {
  if (operationLocked.value) return
  const origin = document.activeElement
  refreshAfterUnlock = false
  const ticket = listScope.begin()
  detailScope.dispose()
  detailLoading.value = false
  detailError.value = null
  selectedLocation.value = null
  loading.value = true
  error.value = null
  requestedPage.value = target
  try {
    const result = ticket.accept(
      await readAvailablePage(target, ticket.signal, (current, signal) =>
        api.list(
          current,
          signal,
          patient.value?.patient_id,
          applied.value.keyword,
          trashed.value,
          applied.value.filters,
        ),
      ),
    )
    if (result.page !== page.value) close()
    requestedPage.value = page.value = result.page
    items.value = result.items
    total.value = result.total
    if (selected.value) {
      const current = result.items.find((item) => item.case_id === selected.value?.case_id)
      if (current) void readDetail(current)
      else close()
    }
  } catch (cause) {
    if (ticket.isCurrent()) {
      error.value = asApiFailure(cause)
      if (!canKeepReadSnapshot(error.value)) {
        clearList()
        close()
      }
    }
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
  if (ticket.isCurrent() && !error.value && requestedCase) {
    // The search is a substring match. Only the exact linked case may open automatically.
    const match = items.value.find((item) => item.case_id === requestedCase)
    requestedCase = ''
    if (match && trashed.value) void openFromList(match)
  }
  if (!fromPager || !ticket.isCurrent()) return
  await nextTick()
  if (
    ticket.isCurrent() &&
    (document.activeElement === document.body || document.activeElement === origin)
  )
    revealPage()
}
async function readDetail(item: CaseSummary) {
  const ticket = detailScope.begin()
  if (
    detail.value &&
    (detail.value.case_id !== item.case_id ||
      detail.value.patient_id !== item.patient_id ||
      detail.value.task_id !== item.task_id)
  )
    detail.value = null
  selectedLocation.value = null
  selected.value = item
  detailError.value = null
  detailLoading.value = true
  try {
    detail.value = ticket.accept(await api.detail(item, ticket.signal))
  } catch (cause) {
    if (ticket.isCurrent()) {
      detailError.value = asApiFailure(cause)
      if (!canKeepReadSnapshot(detailError.value)) detail.value = null
    }
  } finally {
    if (ticket.isCurrent()) detailLoading.value = false
  }
}
async function openFromList(item: CaseSummary) {
  if (operationLocked.value || listPending.value) return
  notice.value = null
  void readDetail(item)
  await nextTick()
  if (selected.value?.case_id !== item.case_id) return
  detailHeading.value?.focus({ preventScroll: true })
  detailHeading.value?.scrollIntoView?.({ block: 'start' })
}
function restartList() {
  requestedCase = ''
  notice.value = null
  close()
  clearList()
  page.value = 1
  return load(1)
}
async function acceptLocation(result: CaseLifecycleState | null) {
  if (result && result.case_id !== selected.value?.case_id) return
  selectedLocation.value = result?.state ?? null
  if (!result || (result.state === 'trashed') === trashed.value) return
  const focused = document.activeElement
  const focusReceipt =
    focused === document.body || detailHeading.value?.closest('section')?.contains(focused)
  const title = (detail.value?.title ?? selected.value?.title) || '未命名病例'
  close()
  clearList()
  notice.value = { id: result.case_id, title, trashed: result.state === 'trashed' }
  if (operationLocked.value) {
    listScope.dispose()
    loading.value = false
    error.value = null
    refreshAfterUnlock = true
  } else void load()
  if (!focusReceipt) return
  await nextTick()
  if (document.activeElement !== document.body && document.activeElement !== focused) return
  noticeElement.value?.focus({ preventScroll: true })
  noticeElement.value?.scrollIntoView?.({ block: 'nearest' })
}
function search(value: CaseSearch) {
  if (operationLocked.value) return
  applied.value = value
  void restartList()
}
function switchView(value: boolean) {
  if (operationLocked.value || trashed.value === value) return
  trashed.value = value
  return restartList()
}
async function showDestination() {
  const destination = notice.value
  if (!destination || operationLocked.value) return
  await switchView(destination.trashed)
  await nextTick()
  if (trashed.value === destination.trashed && document.activeElement === document.body)
    focusListItem(destination.id)
}
function filterPatient(value: Patient | null) {
  if (operationLocked.value) return
  if (patient.value?.patient_id === value?.patient_id) {
    if (value) updatePatient(value)
    return
  }
  profileOpen.value = false
  patient.value = value
  void restartList()
}
function updatePatient(value: Patient) {
  const previous = patient.value
  if (!previous || previous.patient_id !== value.patient_id) return
  patient.value = value
  if (
    applied.value.keyword &&
    (previous.display_name !== value.display_name ||
      previous.external_reference !== value.external_reference)
  ) {
    if (operationLocked.value) refreshAfterUnlock = true
    else void load()
  }
}
watch(
  () => props.generation,
  () => {
    clearList()
    notice.value = null
    detail.value = null
    selectedLocation.value = null
    // Keep unsaved fields and uncertain commands available across authority changes.
    if (operationLocked.value) {
      refreshAfterUnlock = true
      listScope.dispose()
      detailScope.dispose()
      loading.value = false
      detailLoading.value = false
      return
    }
    // Authority changes invalidate reads, not the user's browsing criteria.
    void load()
  },
  { immediate: true },
)
watch(operationLocked, (locked) => {
  if (!locked && refreshAfterUnlock) void load()
})
onScopeDispose(() => {
  window.removeEventListener('beforeunload', warnUnload)
  listScope.dispose()
  detailScope.dispose()
})
</script>
<template>
  <div class="page-heading">
    <h1>病例档案</h1>
    <RouterLink class="button button-primary" to="/workbench"
      ><ScanLine :size="16" aria-hidden="true" />新建检测</RouterLink
    >
  </div>
  <section class="panel" aria-labelledby="case-list-heading" :aria-busy="loading">
    <div class="case-toolbar">
      <h2 id="case-list-heading" tabindex="-1">
        {{
          patient
            ? patient.display_name + (trashed ? '的已回收病例' : '的病例')
            : trashed
              ? '病例回收站'
              : '全部病例'
        }}
      </h2>
      <div class="button-row case-views" role="group" aria-label="病例范围">
        <button
          class="button"
          type="button"
          :disabled="operationLocked"
          :aria-pressed="!trashed"
          @click="switchView(false)"
        >
          在档病例
        </button>
        <button
          class="button"
          type="button"
          :disabled="operationLocked"
          :aria-pressed="trashed"
          @click="switchView(true)"
        >
          <Trash2 :size="16" aria-hidden="true" />
          回收站
        </button>
        <span v-if="patientLocked" role="status">患者资料操作完成后可切换病例。</span>
        <span v-else-if="recycleLocked" role="status">请先完成或核对当前回收操作。</span>
      </div>
      <button class="button" type="button" :disabled="loading || operationLocked" @click="load()">
        <RefreshCw :size="16" aria-hidden="true" />刷新列表
      </button>
    </div>
    <CasePatientFilter
      :generation="generation"
      :api="api"
      :selected="patient"
      :disabled="operationLocked"
      @select="filterPatient"
    >
      <button
        v-if="patient"
        class="button"
        type="button"
        :aria-expanded="profileOpen"
        aria-controls="case-patient-profile"
        :disabled="operationLocked"
        @click="profileOpen = !profileOpen"
      >
        <component :is="profileOpen ? ChevronDown : ChevronRight" :size="16" aria-hidden="true" />
        {{ profileOpen ? '收起患者资料' : '查看患者资料' }}
      </button>
    </CasePatientFilter>
    <div v-if="patient" id="case-patient-profile" :hidden="!profileOpen">
      <CasePatientEditor
        v-if="profileOpen"
        :key="patient.patient_id"
        :api="api"
        :patient-id="patient.patient_id"
        :writable="writable ?? false"
        :disabled="recycleLocked"
        @lock="patientLocked = $event"
        @updated="updatePatient"
      />
    </div>
    <CaseSearchFilters
      ref="filters"
      :api="api"
      :generation="generation"
      :applied="applied"
      :disabled="operationLocked"
      @search="search"
    />
    <div v-if="notice" class="status case-notice">
      <div>
        <p ref="noticeElement" role="status" tabindex="-1">
          已确认「{{ notice.title }}」在{{ notice.trashed ? '回收站' : '在档病例列表' }}中。
        </p>
        <details>
          <summary>核对病例编号</summary>
          <p>{{ notice.id }}</p>
        </details>
      </div>
      <button class="button" type="button" :disabled="operationLocked" @click="showDestination">
        <FolderOpen :size="16" aria-hidden="true" />{{
          notice.trashed ? '查看回收站' : '查看在档病例'
        }}
      </button>
    </div>
    <p v-if="loading" class="status" role="status">正在读取第 {{ requestedPage }} 页病例…</p>
    <div v-else-if="error" ref="listFailure" class="status" role="alert">
      <p>第 {{ requestedPage }} 页病例读取失败。{{ readFailureMessage(error) }}</p>
      <p v-if="total !== null">以下保留第 {{ page }} 页上次读取的结果，仅供查看。</p>
      <div class="retry-actions">
        <button
          class="button"
          type="button"
          :disabled="operationLocked"
          @click="load(requestedPage, true)"
        >
          <RefreshCw :size="16" aria-hidden="true" />重试列表读取
        </button>
        <button
          v-if="requestedPage !== page && total !== null"
          class="button"
          type="button"
          :disabled="operationLocked"
          @click="load(page, true)"
        >
          返回第 {{ page }} 页
        </button>
      </div>
    </div>
    <div v-if="total !== null" ref="results" class="case-results" tabindex="-1">
      <p v-if="pages > 1" class="case-page-indicator">
        <span>第 {{ page }} 页，共 {{ pages }} 页</span>
        <span>共 {{ total }} 条</span>
      </p>
      <p v-if="!items.length" class="status">
        {{
          total
            ? '当前页暂无病例，请返回上一页。'
            : filtered || patient
              ? '没有符合筛选条件的病例。'
              : trashed
                ? '回收站暂无病例。'
                : '暂无已保存病例。'
        }}
      </p>
      <ul v-else class="case-list" aria-label="病例列表">
        <li v-for="item in items" :key="item.case_id">
          <div class="case-summary">
            <strong :id="`case-title-${item.case_id}`">{{ item.title || '未命名病例' }}</strong>
            <span class="muted"
              >患者 {{ item.patient_id.slice(0, 16) }}<wbr />{{ item.patient_id.slice(16) }}</span
            >
          </div>
          <div class="case-source">
            <span>{{ item.capability === 'summary_only' ? '旧摘要' : '影像快照' }}</span>
            <span :id="`case-number-${item.case_id}`" class="muted">
              <template v-if="item.legacy_case_number?.trim()"
                >原编号 {{ item.legacy_case_number }}</template
              >
              <template v-else
                >病例编号 {{ item.case_id.slice(0, 16) }}<wbr />{{
                  item.case_id.slice(16)
                }}</template
              >
            </span>
          </div>
          <div class="case-times">
            <template v-if="item.time_basis === 'imported'">
              <span>原保存时间 {{ item.legacy_saved_at?.trim() || '未记录' }}</span>
              <time class="muted" :datetime="item.created_at"
                >导入 {{ new Date(item.created_at).toLocaleString() }}</time
              >
            </template>
            <template v-else>
              <time :datetime="item.created_at"
                >保存 {{ new Date(item.created_at).toLocaleString() }}</time
              >
              <span v-if="applied.filters.date_from || applied.filters.date_to" class="muted">
                UTC 保存日 {{ new Date(item.created_at).toISOString().slice(0, 10) }}
              </span>
            </template>
          </div>
          <button
            :id="`case-open-${item.case_id}`"
            :aria-describedby="`case-title-${item.case_id} case-number-${item.case_id} case-page-summary`"
            class="button"
            type="button"
            :aria-pressed="selected?.case_id === item.case_id"
            :disabled="operationLocked || listPending"
            @click="openFromList(item)"
          >
            <FolderOpen :size="16" aria-hidden="true" />
            打开病例
          </button>
        </li>
      </ul>
    </div>
    <div v-if="total !== null" class="list-footer">
      <span id="case-page-summary">共 {{ total }} 条 · 第 {{ page }} 页</span>
      <button
        v-if="pages > 1 || items.length > 1"
        type="button"
        class="button back-to-filters"
        :disabled="operationLocked"
        @click="filters?.focusKeyword()"
      >
        <ArrowUp :size="16" aria-hidden="true" />返回筛选
      </button>
      <div v-if="pages > 1" class="pager">
        <button
          class="button"
          type="button"
          :disabled="operationLocked || listPending || page <= 1"
          @click="load(page - 1, true)"
        >
          <ChevronLeft :size="16" aria-hidden="true" />
          上一页
        </button>
        <button
          class="button"
          type="button"
          :disabled="operationLocked || listPending || page >= pages"
          @click="load(page + 1, true)"
        >
          <ChevronRight :size="16" aria-hidden="true" />
          下一页
        </button>
      </div>
    </div>
  </section>
  <section
    v-if="selected"
    class="panel detail-panel"
    aria-label="病例详情"
    :aria-busy="detailLoading"
  >
    <div class="case-toolbar">
      <h2 ref="detailHeading" tabindex="-1">病例详情</h2>
      <button class="button" type="button" :disabled="operationLocked" @click="returnToList">
        <ChevronLeft :size="16" aria-hidden="true" />返回病例列表
      </button>
    </div>
    <p v-if="detailLoading" class="status" role="status">正在读取快照…</p>
    <div v-else-if="detailError" class="status" role="alert">
      <p>病例详情读取失败。{{ readFailureMessage(detailError) }}</p>
      <p v-if="detail">以下保留上次读取的快照，仅供查看。</p>
      <button
        class="button"
        type="button"
        :disabled="operationLocked || listPending"
        @click="readDetail(selected)"
      >
        <RefreshCw :size="16" aria-hidden="true" />重试详情读取
      </button>
    </div>
    <p v-else-if="error" class="status">请先重试列表读取，再继续操作此病例。</p>
    <CaseRecycleActions
      v-if="(detail && !detailPending) || recycleLocked"
      :key="selected.case_id"
      :api="api"
      :generation="generation"
      :case-id="selected.case_id"
      :title="detail?.title ?? selected.title"
      :writable="(writable ?? false) && !patientLocked"
      @lock="recycleLocked = $event"
      @state="acceptLocation"
    />
    <CaseSnapshot
      v-if="detail"
      :key="detail.case_id"
      :api="api"
      :detail="detail"
      :review-location="detailPending || operationLocked ? null : selectedLocation"
    />
  </section>
</template>
<style scoped>
.case-toolbar,
.list-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
  padding: var(--space-5);
}

.case-toolbar h2 {
  font-size: 16px;
  overflow-wrap: anywhere;
}

.case-views {
  margin-right: auto;
}

.case-views .button[aria-pressed='true'] {
  color: var(--accent);
  border-color: var(--accent);
  background: var(--accent-soft);
}

.case-results,
.status {
  scroll-margin-top: var(--space-3);
}

.case-page-indicator {
  display: flex;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
  border-top: 1px solid var(--border);
  padding: var(--space-2) var(--space-5);
  background: var(--surface-muted);
  color: var(--text-secondary);
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}

.case-list {
  list-style: none;
  padding: 0;
  margin: 0;
}

.case-list li {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) minmax(0, 1.15fr) minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4) var(--space-5);
  border-top: 1px solid var(--border);
  overflow-wrap: anywhere;
}

.case-summary,
.case-source,
.case-times {
  display: grid;
  gap: var(--space-1);
}

.case-list li:has([aria-pressed='true']) {
  background: var(--accent-soft);
  box-shadow: inset 3px 0 var(--accent);
}

.list-footer {
  border-top: 1px solid var(--border);
}

.back-to-filters {
  background: transparent;
  border-color: transparent;
  color: var(--accent);
  padding-inline: var(--space-2);
}

.pager {
  display: flex;
  flex-wrap: wrap;
  margin-inline-start: auto;
  gap: var(--space-3);
}

.status {
  padding: var(--space-5);
}

.case-notice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  background: var(--accent-soft);
  overflow-wrap: anywhere;
}

.case-notice > div {
  flex: 1 1 16rem;
  min-width: 0;
}

.case-notice summary {
  width: fit-content;
  padding-block: var(--space-1);
  cursor: pointer;
}

.retry-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-3);
}

.detail-panel {
  margin-top: var(--space-5);
}

@media (width <= 760px) {
  .case-toolbar {
    padding: var(--space-4);
    gap: var(--space-2);
  }

  .case-views {
    order: 1;
    flex-basis: 100%;
  }

  .case-list li {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
    padding: var(--space-4);
  }

  .case-page-indicator {
    padding-inline: var(--space-4);
  }

  .case-source {
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    column-gap: var(--space-3);
  }

  .list-footer {
    padding: var(--space-3) var(--space-4);
    gap: var(--space-2);
    font-size: 14px;
  }

  .pager {
    flex-basis: 100%;
  }

  .pager .button {
    flex: 1;
  }
}
</style>
