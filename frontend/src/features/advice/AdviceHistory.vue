<script setup lang="ts">
import { ChevronLeft, ChevronRight, RefreshCw } from '@lucide/vue'
import { computed, nextTick, onScopeDispose, ref, shallowRef, useTemplateRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { createRequestScope } from '@/shared/api/requestScope'
import {
  asApiFailure,
  canKeepReadSnapshot,
  readFailureMessage,
  type ApiFailure,
} from '@/shared/api/errors'
import { readAvailablePage } from '@/shared/api/pagination'
import {
  adviceSourceKey,
  createAdviceApi,
  matchesAdviceTarget,
  type AdviceDetail,
  type AdviceRequest,
} from './adviceApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  source: Omit<AdviceRequest, 'mode'>
  generation?: number
  disabled: boolean
  selectedId: string | null
}>()
const emit = defineEmits<{ select: [id: string | null] }>()
const api = createAdviceApi(props.client)
const scope = createRequestScope()
const opened = ref(false)
const loading = ref(false)
const requestedPage = ref(1)
const result = shallowRef<Awaited<ReturnType<typeof api.list>> | null>(null)
const error = shallowRef<ApiFailure | null>(null)
const toolbar = useTemplateRef<HTMLElement>('toolbar')
const refreshButton = useTemplateRef<HTMLButtonElement>('refreshButton')
const pages = computed(() =>
  result.value ? Math.max(1, Math.ceil(result.value.total / result.value.page_size)) : 0,
)
function usable(item: AdviceDetail) {
  return (
    item.status === 'succeeded' &&
    !item.stale &&
    matchesAdviceTarget(item, { ...props.source, mode: item.requested_mode })
  )
}
function clearSelection() {
  if (props.selectedId) emit('select', null)
}
function clearPage() {
  scope.dispose()
  result.value = null
  error.value = null
  loading.value = false
}
async function load(target = requestedPage.value) {
  if (props.disabled || loading.value) return
  const fromToolbar = toolbar.value?.contains(document.activeElement)
  clearSelection()
  const ticket = scope.begin()
  const source = props.source
  requestedPage.value = target
  loading.value = true
  error.value = null
  try {
    const available = await readAvailablePage(target, ticket.signal, (page, signal) =>
      api.list(source, page, signal),
    )
    result.value = ticket.accept(available)
    requestedPage.value = available.page
  } catch (cause) {
    if (ticket.isCurrent()) {
      error.value = asApiFailure(cause)
      if (!canKeepReadSnapshot(error.value)) result.value = null
    }
  } finally {
    if (ticket.isCurrent()) {
      loading.value = false
      await nextTick()
      if (fromToolbar && ticket.isCurrent() && document.activeElement === document.body)
        refreshButton.value?.focus({ preventScroll: true })
    }
  }
}
function toggle() {
  if (props.disabled) return
  opened.value = !opened.value
  if (opened.value) void load()
  else {
    clearSelection()
    clearPage()
  }
}
function select(item: AdviceDetail) {
  if (!props.disabled && !loading.value && !error.value && usable(item))
    emit('select', item.advice_id)
}
watch(
  [() => adviceSourceKey(props.source), () => props.generation],
  ([source], [previousSource]) => {
    clearSelection()
    clearPage()
    if (source !== previousSource) requestedPage.value = 1
  },
  { flush: 'sync' },
)
onScopeDispose(() => scope.dispose())
</script>
<template>
  <section class="advice-history" aria-label="已有建议">
    <button
      class="button"
      type="button"
      :disabled="disabled"
      :aria-expanded="opened"
      @click="toggle"
    >
      {{ opened ? '收起已有建议' : '查看已有建议' }}
    </button>
    <template v-if="opened">
      <p>刷新、翻页、收起列表或切换版本，会取消从列表选中的建议。</p>
      <p v-if="result" role="status">
        第 {{ result.page }} / {{ pages }} 页，共 {{ result.total }} 条
      </p>
      <div ref="toolbar" :class="{ 'read-error': error }">
        <p v-if="error" role="alert">
          <strong>读取第 {{ requestedPage }} 页建议失败。</strong>{{ readFailureMessage(error) }}
          <template v-if="result">下方是第 {{ result.page }} 页的上次结果，暂时只供查看。</template>
        </p>
        <div class="button-row">
          <button
            ref="refreshButton"
            class="button"
            :class="{ 'button-primary': error }"
            type="button"
            :disabled="disabled || loading"
            @click="load()"
          >
            <RefreshCw :size="16" aria-hidden="true" />
            {{ error ? '重试读取建议' : '刷新已有建议' }}
          </button>
          <button
            v-if="error && requestedPage !== (result?.page ?? 1)"
            class="button"
            type="button"
            :disabled="disabled"
            @click="load(result?.page ?? 1)"
          >
            返回第 {{ result?.page ?? 1 }} 页
          </button>
          <template v-if="result && pages > 1 && !error">
            <button
              class="button"
              type="button"
              :disabled="disabled || loading || result.page <= 1"
              @click="load(result.page - 1)"
            >
              <ChevronLeft :size="16" aria-hidden="true" />
              上一页建议
            </button>
            <button
              class="button"
              type="button"
              :disabled="disabled || loading || result.page >= pages"
              @click="load(result.page + 1)"
            >
              <ChevronRight :size="16" aria-hidden="true" />
              下一页建议
            </button>
          </template>
        </div>
      </div>
      <p v-if="loading" role="status">正在读取第 {{ requestedPage }} 页建议…</p>
      <p v-else-if="!error && !result">请刷新已有建议，读取当前版本的记录。</p>
      <p v-else-if="!error && result && !result.items.length">当前影像和模型暂无建议。</p>
      <article v-for="item in result?.items" :key="item.advice_id">
        <h4>
          {{
            item.provider === 'ai' ? 'AI 建议' : item.provider === 'local' ? '本地建议' : '辅助建议'
          }}
          · {{ item.target.source === 'raw' ? '原始结果' : '正式复核' }}
        </h4>
        <p class="muted">
          {{
            {
              queued: '等待生成',
              running: '生成中',
              succeeded: '已完成',
              failed: '生成失败',
              interrupted: '已中断',
            }[item.status]
          }}
          ·
          <time :datetime="item.created_at">{{ new Date(item.created_at).toLocaleString() }}</time>
        </p>
        <details>
          <summary>查看建议编号与版本</summary>
          <p>建议编号 {{ item.advice_id }}</p>
          <p>
            结果版本
            {{ item.target.source === 'raw' ? item.target.raw_version : item.target.revision_id }}
          </p>
        </details>
        <p v-if="item.stale">结果已有新版本，此建议仅供查阅。</p>
        <p v-else-if="item.status === 'succeeded' && !usable(item)">
          此建议来自另一版本，不能用于当前报告。
        </p>
        <p v-if="item.warning_code" role="alert">提示：{{ item.warning_code }}</p>
        <p class="advice-text">{{ item.text }}</p>
        <div v-if="usable(item)" class="button-row">
          <button
            class="button"
            type="button"
            :disabled="disabled || loading || !!error || selectedId === item.advice_id"
            @click="select(item)"
          >
            {{ selectedId === item.advice_id ? '已选用于新报告' : '选择此建议用于新报告' }}
          </button>
          <slot v-if="selectedId === item.advice_id" name="selected" />
        </div>
      </article>
    </template>
  </section>
</template>
<style scoped>
.advice-history {
  display: grid;
  gap: var(--space-3);
  overflow-wrap: anywhere;
}

.advice-history > .button {
  justify-self: start;
}

.read-error {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
  border: 1px solid var(--notice-border);
  border-radius: var(--radius-md);
  background: var(--notice-bg);
}

article {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  padding: var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

h4 {
  margin: 0;
}

summary {
  width: fit-content;
  max-width: 100%;
  color: var(--text-secondary);
  cursor: pointer;
}

.advice-text {
  white-space: pre-wrap;
}
</style>
