<script setup lang="ts">
import { ChevronLeft, ChevronRight, Download, FolderOpen, RefreshCw } from '@lucide/vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import ReportRecycleActions from './ReportRecycleActions.vue'
import ReportRecordSummary from './ReportRecordSummary.vue'
import { computed, nextTick, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { createRequestScope } from '@/shared/api/requestScope'
import { readAvailablePage } from '@/shared/api/pagination'
import {
  asApiFailure,
  canKeepReadSnapshot,
  readFailureMessage,
  type ApiFailure,
} from '@/shared/api/errors'
import {
  canDownloadReport,
  createReportsApi,
  reportDownloadMessage,
  type ReportDetail,
  type ReportLifecycleState,
} from './reportsApi'
import { useReportPolling } from './useReportPolling'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  generation: number
  writable?: boolean
  requestedReport?: { id: string }
}>()
const emit = defineEmits<{ clearRequest: [] }>()
const focusedReport = ref('')
const trashed = ref(false),
  recycleId = ref(''),
  recycleLocked = ref(false),
  notice = ref('')
let refreshAfterUnlock = false
function lockRecycle(value: boolean) {
  recycleLocked.value = value
}
onBeforeRouteLeave(() => !recycleLocked.value)
onBeforeRouteUpdate(() => !recycleLocked.value)
function beforeUnload(event: BeforeUnloadEvent) {
  if (!recycleLocked.value) return
  event.preventDefault()
  event.returnValue = ''
}
window.addEventListener('beforeunload', beforeUnload)
function chooseRecycle(id: string) {
  if (!recycleLocked.value && !loading.value) recycleId.value = recycleId.value === id ? '' : id
}
function changeList() {
  if (recycleLocked.value) return
  trashed.value = !!focusedReport.value || !trashed.value
  focusedReport.value = ''
  emit('clearRequest')
  void load()
}
function recycled(location: ReportLifecycleState['state']) {
  const id = recycleId.value
  void load(page.value, focusedReport.value ? 'refresh' : 'replace')
  notice.value = `已确认报告 ${id} 在${location === 'trashed' ? '回收站' : '正常列表'}中。`
}
const heading = ref<HTMLElement | null>(null)
const retryButton = ref<HTMLButtonElement | null>(null)
const api = createReportsApi(props.client)
const opened = ref(false),
  loading = ref(false),
  total = ref<number | null>(null)
const listPages = reactive({ active: 1, trashed: 1 })
const location = computed(() => (trashed.value ? 'trashed' : 'active'))
const page = computed(() => listPages[location.value])
const requestedPage = ref(1)
const changingPage = computed(() => !focusedReport.value && requestedPage.value !== page.value)
const items = shallowRef<ReportDetail[]>([])
const prepared = shallowRef<{ report: ReportDetail; url: string } | null>(null)
const downloadTarget = shallowRef<ReportDetail | null>(null)
const error = shallowRef<ApiFailure | null>(null),
  downloadError = shallowRef<ApiFailure | null>(null)
const downloading = computed(() => !!downloadTarget.value && !downloadError.value)
const listScope = createRequestScope(),
  downloadScope = createRequestScope()
const pages = computed(() => Math.max(1, Math.ceil((total.value ?? 0) / 20)))
const followedReport = computed(() => {
  const report = items.value[0]
  return opened.value && report?.report_id === focusedReport.value ? report : null
})
function stopDownload() {
  downloadScope.dispose()
  downloadTarget.value = null
  downloadError.value = null
}
function releaseFile() {
  if (prepared.value) URL.revokeObjectURL(prepared.value.url)
  prepared.value = null
}
function clearDownload() {
  stopDownload()
  releaseFile()
}
function stillAvailable(report: ReportDetail) {
  return items.value.some(
    (item) =>
      item.report_id === report.report_id &&
      item.format === report.format &&
      canDownloadReport(item),
  )
}
function clearList() {
  items.value = []
  total.value = null
  clearDownload()
}
function focusHeading() {
  heading.value?.focus({ preventScroll: true })
  heading.value?.scrollIntoView?.({ block: 'start' })
}
async function load(target = page.value, mode: 'replace' | 'refresh' | 'browse' = 'replace') {
  if (recycleLocked.value) return
  const origin = document.activeElement
  const retrying = !!error.value
  refreshAfterUnlock = false
  notice.value = ''
  recycleId.value = ''
  requestedPage.value = target
  const turningPage = changingPage.value
  if (mode === 'replace') clearList()
  else if (turningPage && downloading.value) stopDownload()
  const ticket = listScope.begin()
  loading.value = true
  error.value = null
  try {
    if (focusedReport.value) {
      items.value = [ticket.accept(await api.detail(focusedReport.value, ticket.signal))]
    } else {
      const result = ticket.accept(
        await readAvailablePage(target, ticket.signal, (current, signal) =>
          api.list(current, signal, trashed.value),
        ),
      )
      requestedPage.value = listPages[location.value] = result.page
      items.value = result.items
      total.value = result.total
    }
    if (prepared.value && !stillAvailable(prepared.value.report)) releaseFile()
    if (downloadTarget.value && !stillAvailable(downloadTarget.value)) stopDownload()
  } catch (cause) {
    if (!ticket.isCurrent()) return
    error.value = asApiFailure(cause)
    if (!canKeepReadSnapshot(error.value)) clearList()
  } finally {
    if (ticket.isCurrent()) {
      loading.value = false
      if (mode === 'browse' && (turningPage || retrying || error.value)) {
        await nextTick()
        if (
          ticket.isCurrent() &&
          opened.value &&
          (document.activeElement === document.body || document.activeElement === origin)
        ) {
          if (retryButton.value) {
            retryButton.value.focus({ preventScroll: true })
            retryButton.value.closest('[role="alert"]')?.scrollIntoView?.({ block: 'start' })
          } else focusHeading()
        }
      }
    }
  }
}
useReportPolling(followedReport, loading, error, () => load(page.value, 'refresh'))
function cancelDownload() {
  const id = downloadTarget.value?.report_id
  stopDownload()
  document.getElementById(`report-prepare-${id}`)?.focus()
}
async function download(report: ReportDetail, event: MouseEvent) {
  if (downloading.value && downloadTarget.value?.report_id === report.report_id) return
  const trigger = event.currentTarget
  const ticket = downloadScope.begin()
  downloadTarget.value = report
  downloadError.value = null
  try {
    const blob = ticket.accept(await api.download(report, ticket.signal))
    const restoreFocus = document.activeElement === trigger
    const url = URL.createObjectURL(blob)
    releaseFile()
    prepared.value = { report, url }
    downloadTarget.value = null
    if (restoreFocus) {
      await nextTick()
      if (ticket.isCurrent() && document.activeElement === document.body)
        document.getElementById(`report-file-${report.report_id}`)?.focus({ preventScroll: true })
    }
  } catch (cause) {
    if (ticket.isCurrent()) downloadError.value = asApiFailure(cause)
  }
}
function toggle() {
  if (recycleLocked.value) return
  opened.value = !opened.value
  if (opened.value) void load()
  else {
    listScope.dispose()
    loading.value = false
    clearList()
  }
}
function showAll() {
  if (recycleLocked.value) return
  focusedReport.value = ''
  emit('clearRequest')
  void load()
}
let lastRequest: typeof props.requestedReport
watch(
  [() => props.requestedReport, recycleLocked],
  async ([request, locked]) => {
    if (locked) return
    if (!request) {
      lastRequest = undefined
      if (focusedReport.value) {
        focusedReport.value = ''
        if (opened.value) void load()
      }
      return
    }
    if (request === lastRequest) return
    lastRequest = request
    trashed.value = false
    focusedReport.value = request.id
    opened.value = true
    void load()
    await nextTick()
    if (opened.value && focusedReport.value === request.id) focusHeading()
  },
  { immediate: true },
)
watch(
  () => props.generation,
  () => {
    listScope.dispose()
    loading.value = false
    if (recycleLocked.value) {
      clearDownload()
      refreshAfterUnlock = true
      return
    }
    if (opened.value) void load()
    else clearList()
  },
)
watch(recycleLocked, (locked) => {
  if (!locked && refreshAfterUnlock && opened.value) void load()
})
onScopeDispose(() => {
  window.removeEventListener('beforeunload', beforeUnload)
  listScope.dispose()
  clearDownload()
})
</script>
<template>
  <section class="panel reports-panel" aria-label="报告记录">
    <div class="report-toolbar">
      <h2 ref="heading" tabindex="-1">报告记录</h2>
      <button
        class="button"
        type="button"
        :aria-expanded="opened"
        :disabled="recycleLocked"
        @click="toggle"
      >
        {{ opened ? '收起报告' : '查看报告' }}
      </button>
    </div>
    <template v-if="opened">
      <div v-if="!focusedReport" class="report-toolbar report-scope">
        <p class="muted">显示工作区全部报告，病例筛选不影响这里的列表。下载使用已保存的文件。</p>
        <button class="button" type="button" :disabled="recycleLocked" @click="changeList">
          {{ trashed ? '返回正常报告' : '查看报告回收站' }}
        </button>
      </div>
      <p v-if="trashed" role="status">报告回收站：文件保留，可查看、下载或恢复。</p>
      <p v-if="notice" role="status">{{ notice }}</p>
      <p v-if="loading && (!focusedReport || !items.length)" role="status">
        {{ changingPage ? `正在读取第 ${requestedPage} 页报告…` : '正在读取报告…' }}
      </p>
      <div v-if="error" class="report-toolbar report-alert" role="alert">
        <span>
          {{ focusedReport ? '报告记录读取失败。' : `第 ${requestedPage} 页读取失败。`
          }}{{ readFailureMessage(error) }}
          <template v-if="changingPage && total !== null">仍显示第 {{ page }} 页的记录。</template>
          <template v-else-if="items.length">当前显示上次读取的记录。</template>
        </span>
        <button
          ref="retryButton"
          class="button"
          type="button"
          :disabled="recycleLocked || loading"
          @click="load(requestedPage, 'browse')"
        >
          <RefreshCw :size="16" aria-hidden="true" />重试读取报告
        </button>
        <button
          v-if="changingPage"
          type="button"
          class="button"
          :disabled="recycleLocked || loading"
          @click="load(page, 'browse')"
        >
          返回第 {{ page }} 页
        </button>
      </div>
      <ul v-if="items.length">
        <li v-for="report in items" :key="report.report_id">
          <ReportRecordSummary :report="report" />
          <p v-if="report.status === 'succeeded' && !canDownloadReport(report)" class="muted">
            此格式暂不支持下载。支持的格式为 PNG、Word（DOCX）和 ZIP。
          </p>
          <div class="report-download">
            <a
              v-if="prepared?.report.report_id === report.report_id"
              :id="`report-file-${report.report_id}`"
              class="button button-primary"
              :href="prepared.url"
              :download="`${report.report_id}.${report.format}`"
              :aria-describedby="`report-identity-${report.report_id}`"
              ><Download :size="16" aria-hidden="true" />保存
              {{ report.format.toUpperCase() }} 文件</a
            >
            <button
              v-else-if="canDownloadReport(report)"
              :id="`report-prepare-${report.report_id}`"
              class="button"
              :class="{ 'button-primary': focusedReport }"
              type="button"
              :disabled="changingPage && loading"
              :aria-disabled="downloading && downloadTarget?.report_id === report.report_id"
              :aria-describedby="`report-identity-${report.report_id}`"
              @click="download(report, $event)"
            >
              <Download :size="16" aria-hidden="true" />
              {{
                downloadError && downloadTarget?.report_id === report.report_id
                  ? '重试下载'
                  : '准备下载'
              }}
            </button>
            <button
              v-if="!['queued', 'running'].includes(report.status)"
              class="button"
              type="button"
              :disabled="loading || recycleLocked"
              :aria-expanded="recycleId === report.report_id"
              :aria-describedby="`report-identity-${report.report_id}`"
              @click="chooseRecycle(report.report_id)"
            >
              {{ recycleId === report.report_id ? '收起回收操作' : '管理回收状态' }}
            </button>
          </div>
          <template v-if="downloadTarget?.report_id === report.report_id">
            <div v-if="downloading" class="report-toolbar download-progress">
              <span role="status">正在读取下载文件…</span>
              <button type="button" class="button" @click="cancelDownload">取消准备</button>
            </div>
            <p v-if="downloadError" role="alert">{{ reportDownloadMessage(downloadError) }}</p>
          </template>
          <p v-if="['queued', 'running'].includes(report.status)" class="muted">
            报告结束后可移入回收站。
          </p>
          <ReportRecycleActions
            v-if="recycleId === report.report_id"
            :key="report.report_id"
            :api="api"
            :report-id="report.report_id"
            :writable="!!writable"
            :listed-in="focusedReport ? undefined : location"
            @lock="lockRecycle"
            @changed="recycled"
          />
        </li>
      </ul>
      <p v-else-if="!loading && !error">{{ trashed ? '报告回收站为空。' : '当前页暂无报告。' }}</p>
      <div class="report-toolbar">
        <template v-if="focusedReport">
          <button class="button" type="button" :disabled="recycleLocked" @click="showAll">
            <FolderOpen :size="16" aria-hidden="true" />返回全部报告
          </button>
          <button class="button" type="button" :disabled="recycleLocked" @click="changeList">
            查看报告回收站
          </button>
        </template>
        <template v-else>
          <span
            >第 {{ total === null ? requestedPage : page }} 页<template v-if="total !== null">
              · 共 {{ total }} 份</template
            ></span
          >
          <button
            class="button"
            type="button"
            :disabled="recycleLocked || loading || !!error || page <= 1"
            @click="load(page - 1, 'browse')"
          >
            <ChevronLeft :size="16" aria-hidden="true" />
            上一页报告
          </button>
          <button
            class="button"
            type="button"
            :disabled="recycleLocked || loading || !!error || page >= pages"
            @click="load(page + 1, 'browse')"
          >
            <ChevronRight :size="16" aria-hidden="true" />
            下一页报告
          </button>
        </template>
        <button
          v-if="!error"
          class="button"
          type="button"
          :disabled="recycleLocked || loading"
          @click="load(page, 'browse')"
        >
          <RefreshCw :size="16" aria-hidden="true" />
          刷新报告
        </button>
      </div>
    </template>
  </section>
</template>
<style scoped>
.reports-panel {
  display: grid;
  gap: var(--space-3);
  margin-top: var(--space-5);
  padding: var(--space-5);
  overflow-wrap: anywhere;
}

.report-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
}

.report-scope {
  justify-content: space-between;
}

.download-progress,
.report-alert {
  font-size: 14px;
}

.download-progress,
.report-download + [role='alert'] {
  margin-top: var(--space-2);
}

.report-download {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
}

.report-download [aria-disabled='true'] {
  opacity: 0.6;
  cursor: wait;
}

.report-alert {
  scroll-margin-top: var(--space-4);
  padding: var(--space-3);
  border: 1px solid var(--notice-border);
  border-radius: var(--radius-md);
  background: var(--notice-bg);
  color: var(--notice-text);
}

ul {
  list-style: none;
  padding: 0;
}

li {
  padding-block: var(--space-4);
  border-bottom: 1px solid var(--border);
}
</style>
