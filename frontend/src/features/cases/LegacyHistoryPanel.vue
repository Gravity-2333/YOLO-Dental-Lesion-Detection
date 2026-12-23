<script setup lang="ts">
import { ListFilter, RefreshCw } from '@lucide/vue'
import HistoryPager from './HistoryPager.vue'
import HistoryRecycleActions from './HistoryRecycleActions.vue'
import HistoryBatchActions from './HistoryBatchActions.vue'
import { useHistoryRecycleGuard } from './useHistoryRecycleGuard'
import { useHistoryPages, type HistoryReadMode } from './useHistoryPages'
import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
import { createRequestScope } from '@/shared/api/requestScope'
import { readAvailablePage } from '@/shared/api/pagination'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import LegacyHistoryDetail from './LegacyHistoryDetail.vue'
import { canKeepHistorySnapshot, historyReadMessage } from './taskHistoryApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  generation: number
  writable?: boolean
}>()
const recycle = useHistoryRecycleGuard(props.client, () => void load())
const emit = defineEmits<{ report: [id: string] }>()
const opened = ref(false),
  loading = ref(false)
const { page, pages, total, requestedPage, resetPages, acceptPage, revealPage } = useHistoryPages(
  recycle.trashed,
)
const items = shallowRef<components['schemas']['LegacyHistorySummary'][]>([])
const error = shallowRef<ApiFailure | null>(null)
const scope = createRequestScope()
const selectedKey = ref('')
const detailVersion = ref(0)
const patientInput = ref(''),
  patientReference = ref('')
const editing = computed(() => patientInput.value !== patientReference.value)
const filterForm = ref<HTMLFormElement | null>(null)
const patientField = ref<HTMLInputElement | null>(null)
function restoreFilter() {
  if (recycle.locked.value) return
  patientInput.value = patientReference.value
  patientField.value?.focus({ preventScroll: true })
}
function filterPatient() {
  if (recycle.locked.value || !editing.value) return
  patientReference.value = patientInput.value
  resetPages()
  void load()
}
function filterFromRow(reference: string) {
  if (recycle.locked.value || editing.value) return
  patientInput.value = reference
  filterPatient()
  filterForm.value?.focus({ preventScroll: true })
  filterForm.value?.scrollIntoView?.({ block: 'start' })
}
function clearFilter() {
  if (recycle.locked.value) return
  patientInput.value = ''
  filterPatient()
}
let refreshAfterUnlock = false
async function load(target = page.value, mode: HistoryReadMode = 'replace') {
  if (recycle.locked.value) return
  const origin = document.activeElement
  const previousPage = page.value
  const retrying = !!error.value
  const reference = patientReference.value
  refreshAfterUnlock = false
  recycle.notice.value = ''
  recycle.selectedId.value = ''
  if (mode === 'replace') {
    selectedKey.value = ''
    total.value = null
    items.value = []
  }
  const ticket = scope.begin()
  requestedPage.value = target
  loading.value = true
  error.value = null
  try {
    const result = ticket.accept(
      await readAvailablePage(target, ticket.signal, (current, signal) =>
        props.client.request('/history/legacy', {
          query: {
            page: current,
            page_size: 20,
            patient_reference: reference,
            trashed: recycle.trashed.value,
          },
          signal,
          decode(value) {
            const valuePage = decodeSchema('Page_LegacyHistorySummary_', value)
            if (
              valuePage.page !== current ||
              valuePage.page_size !== 20 ||
              valuePage.items.length > 20 ||
              (reference && valuePage.items.some((item) => item.patient_reference !== reference)) ||
              new Set(valuePage.items.map((item) => item.record_key)).size !==
                valuePage.items.length
            )
              return invalidResponse()
            return valuePage
          },
        }),
      ),
    )
    acceptPage(result)
    items.value = result.items
    if (selectedKey.value && result.items.some((item) => item.record_key === selectedKey.value))
      detailVersion.value++
    else selectedKey.value = ''
  } catch (cause) {
    if (!ticket.isCurrent()) return
    error.value = asApiFailure(cause)
    if (!canKeepHistorySnapshot(error.value)) {
      selectedKey.value = ''
      items.value = []
      total.value = null
    }
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
  if (mode === 'browse' && (error.value || retrying || previousPage !== page.value))
    await revealPage(origin, ticket.isCurrent)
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
    scope.dispose()
    items.value = []
  }
}
watch(
  () => props.generation,
  () => {
    if (recycle.locked.value) {
      refreshAfterUnlock = true
      scope.dispose()
      loading.value = false
      return
    }
    scope.dispose()
    loading.value = false
    items.value = []
    total.value = null
    if (opened.value) void load(page.value, 'refresh')
  },
)
watch(recycle.locked, (locked) => {
  if (!locked && refreshAfterUnlock && opened.value) void load()
})
onScopeDispose(() => scope.dispose())
</script>
<template>
  <section class="panel legacy-history" aria-label="旧版检测历史">
    <div class="history-toolbar">
      <h2>旧版检测历史</h2>
      <button
        class="button"
        type="button"
        :aria-expanded="opened"
        :disabled="recycle.locked.value"
        @click="toggle"
      >
        {{ opened ? '收起旧历史' : '查看旧历史' }}
      </button>
    </div>
    <template v-if="opened">
      <p class="muted">
        旧版保存的摘要，不代表可重开的影像快照。患者编号与时间按旧记录原文显示，不自动关联新版任务。
      </p>
      <form
        ref="filterForm"
        class="history-toolbar history-filter"
        aria-label="按原患者编号筛选"
        tabindex="-1"
        @submit.prevent="filterPatient"
      >
        <label class="field"
          >原患者编号
          <input
            ref="patientField"
            v-model="patientInput"
            :disabled="recycle.locked.value"
            maxlength="200"
            placeholder="留空显示全部旧历史"
            @input="recycle.selectedId.value = ''"
          />
        </label>
        <button
          class="button"
          :class="{ 'button-primary': editing }"
          type="submit"
          :disabled="recycle.locked.value || !editing"
        >
          <ListFilter :size="16" aria-hidden="true" />筛选旧历史
        </button>
        <button
          v-if="editing"
          class="button"
          type="button"
          :disabled="recycle.locked.value"
          @click="restoreFilter"
        >
          还原筛选
        </button>
        <button
          v-if="patientReference"
          class="button"
          type="button"
          :disabled="recycle.locked.value"
          @click="clearFilter"
        >
          显示全部旧历史
        </button>
      </form>
      <p v-if="editing" class="pending-filter" role="status">
        编号尚未应用。{{
          patientReference ? `列表仍按原编号「${patientReference}」筛选。` : '列表仍显示全部患者。'
        }}
        请先应用或还原筛选，再管理回收状态。
      </p>
      <p v-else-if="patientReference" class="muted" role="status">
        已按原患者编号「{{ patientReference }}」精确筛选
      </p>
      <HistoryBatchActions
        :key="`${patientReference}:${recycle.trashed.value}`"
        :api="recycle.api"
        kind="legacy"
        :patient="patientReference"
        :trashed="!recycle.trashed.value"
        :writable="!!writable && !recycle.singleLocked.value"
        :preview-disabled="editing || loading || !!error"
        @lock="recycle.batchLocked.value = $event"
        @changed="recycle.changed"
      >
        <button
          class="button"
          type="button"
          :disabled="recycle.locked.value"
          @click="toggleRecycleList"
        >
          {{ recycle.trashed.value ? '返回正常旧历史' : '查看旧历史回收站' }}
        </button>
      </HistoryBatchActions>
      <p v-if="recycle.notice.value" role="status">{{ recycle.notice.value }}</p>
      <p v-if="loading" role="status">正在读取第 {{ requestedPage }} 页旧历史…</p>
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
          <RefreshCw :size="16" aria-hidden="true" />重试旧历史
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
        {{ recycle.trashed.value ? '旧历史回收站' : '旧历史' }} · 第 {{ page }} / {{ pages }} 页 ·
        共 {{ total }} 条
      </p>
      <ul v-if="items.length">
        <li v-for="item in items" :key="item.record_key">
          <h3>{{ item.image_name || '未记录图片名' }}</h3>
          <p :id="`legacy-patient-${item.record_key}`" class="legacy-meta">
            <span>{{ item.created_at_text || '未记录时间' }}</span>
            <span>原患者编号 {{ item.patient_reference }}</span>
          </p>
          <p>记录 {{ item.legacy_id || '未记录编号' }} · 模型 {{ item.model || '未记录' }}</p>
          <p>
            检测数量 {{ item.detection_count_text || '未记录' }} · 类别
            {{ item.classes_text || '未记录' }}
          </p>
          <p>最高置信度 {{ item.confidence_text || '未记录' }} · {{ item.level }}</p>
          <details v-if="item.advice">
            <summary>查看当时保存的建议</summary>
            <p class="advice">{{ item.advice }}</p>
          </details>
          <div class="history-toolbar">
            <button
              class="button"
              type="button"
              :aria-expanded="selectedKey === item.record_key"
              @click="selectedKey = selectedKey === item.record_key ? '' : item.record_key"
            >
              {{ selectedKey === item.record_key ? '收起检测明细' : '查看检测明细' }}
            </button>
            <button
              v-if="
                !patientReference && item.patient_reference && item.patient_reference.length <= 200
              "
              class="button"
              type="button"
              :aria-describedby="`legacy-patient-${item.record_key}`"
              :disabled="editing || loading || recycle.locked.value"
              @click="filterFromRow(item.patient_reference)"
            >
              <ListFilter :size="16" aria-hidden="true" />按此编号筛选
            </button>
            <button
              class="button"
              type="button"
              :disabled="editing || loading || recycle.locked.value"
              :aria-expanded="recycle.selectedId.value === item.record_key"
              @click="recycle.toggleRecord(item.record_key)"
            >
              {{
                recycle.selectedId.value === item.record_key ? '收起回收操作' : '管理历史回收状态'
              }}
            </button>
          </div>
          <HistoryRecycleActions
            v-if="recycle.selectedId.value === item.record_key"
            :key="item.record_key"
            :api="recycle.api"
            kind="legacy"
            :resource-id="item.record_key"
            :listed-as-trashed="recycle.trashed.value"
            :record-label="`原患者编号 ${item.patient_reference} · ${item.image_name || item.legacy_id || item.record_key}`"
            :writable="!!writable && !recycle.batchLocked.value"
            @lock="recycle.singleLocked.value = $event"
            @changed="recycle.changed"
          />
          <LegacyHistoryDetail
            v-if="selectedKey === item.record_key"
            :key="item.record_key"
            :client="client"
            :record-key="item.record_key"
            :refresh-version="detailVersion"
            @report="emit('report', $event)"
          />
        </li>
      </ul>
      <p v-else-if="!loading && !error" ref="resultStart" tabindex="-1">
        {{ recycle.trashed.value ? '回收站中暂无符合条件的旧历史。' : '当前页暂无旧历史。' }}
      </p>
      <HistoryPager
        kind="legacy"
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
.legacy-history {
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

.history-filter {
  align-items: flex-end;
  scroll-margin-top: var(--space-4);
}

.history-filter .field {
  width: min(100%, 320px);
  min-width: 0;
}

.pending-filter {
  font-size: 14px;
  color: var(--notice-text);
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

.legacy-meta {
  display: flex;
  flex-wrap: wrap;
  column-gap: var(--space-3);
}

.advice {
  white-space: pre-wrap;
}
</style>
