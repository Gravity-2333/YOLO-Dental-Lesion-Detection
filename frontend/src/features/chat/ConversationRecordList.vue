<script setup lang="ts" generic="T extends ConversationSummary | LegacyConversationSummary">
import { ChevronLeft, ChevronRight, RefreshCw } from '@lucide/vue'
import { computed } from 'vue'
import type { ConversationSummary, LegacyConversationSummary } from './conversationsApi'
import { conversationKey } from './useConversationBrowser'
import { useTitleDraftStatus } from './conversationTitleDrafts'

const props = defineProps<{
  items: T[]
  page: number
  total: number | null
  loading: boolean
  error: string
  disabled?: boolean
  legacy?: boolean
  patientFiltered?: boolean
  selectedKey: string
  detailId: string
}>()
const emit = defineEmits<{
  select: [item: T, trigger: HTMLElement]
  navigate: [page: number]
  refresh: []
}>()
const hasTitleDraft = useTitleDraftStatus()
const pages = computed(() => Math.max(1, Math.ceil((props.total ?? 0) / 20)))
const dateFormat = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})
function updatedTime(item: T) {
  const stamp = 'updated_at' in item ? item.updated_at : item.updated_at_text
  if ('updated_at_text' in item && !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(stamp)) return stamp
  const timestamp = Date.parse(stamp)
  return Number.isFinite(timestamp) ? dateFormat.format(timestamp) : stamp
}
function choose(item: T, event: MouseEvent) {
  if (event.currentTarget instanceof HTMLElement) emit('select', item, event.currentTarget)
}
</script>
<template>
  <div class="record-list">
    <div class="button-row">
      <button
        v-if="!error"
        class="button"
        type="button"
        :disabled="loading || disabled"
        @click="emit('refresh')"
      >
        <RefreshCw :size="16" aria-hidden="true" />{{ legacy ? '刷新旧版对话' : '刷新对话记录' }}
      </button>
      <p v-if="total !== null" class="muted">第 {{ page }} / {{ pages }} 页，共 {{ total }} 条</p>
    </div>
    <p v-if="loading" role="status">{{ legacy ? '正在读取旧记录…' : '正在读取对话…' }}</p>
    <div v-if="error" role="alert" class="button-row">
      <p>{{ error }}<template v-if="total !== null"> 当前显示上次读取的列表。</template></p>
      <button class="button" type="button" :disabled="disabled" @click="emit('refresh')">
        <RefreshCw :size="16" aria-hidden="true" />{{
          legacy ? '重试读取旧对话列表' : '重试读取对话列表'
        }}
      </button>
    </div>
    <p v-else-if="!loading && total === 0">
      没有符合条件的{{ legacy ? '旧版对话' : '结果对话' }}。
    </p>
    <ul v-if="items.length">
      <li v-for="item in items" :key="conversationKey(item)">
        <button
          :id="detailId + '-' + conversationKey(item)"
          type="button"
          class="record-title"
          :disabled="disabled || loading"
          :aria-expanded="selectedKey === conversationKey(item)"
          :aria-controls="selectedKey === conversationKey(item) ? detailId : undefined"
          @click="choose(item, $event)"
        >
          {{ item.title || '未命名对话' }}
        </button>
        <div class="record-meta">
          <strong v-if="hasTitleDraft(item)">标题未保存</strong>
          <span v-if="!patientFiltered && !legacy">患者 {{ item.patient_id }}</span>
          <span v-if="'stale' in item">{{ item.stale ? '旧版本' : '当前版本' }}</span>
          <span v-if="'updated_at' in item || item.updated_at_text"
            >更新于 {{ updatedTime(item) }}</span
          >
        </div>
      </li>
    </ul>
    <div v-if="total !== null && pages > 1" class="button-row">
      <button
        class="button"
        type="button"
        :disabled="loading || disabled || page <= 1"
        @click="emit('navigate', page - 1)"
      >
        <ChevronLeft :size="16" aria-hidden="true" />{{ legacy ? '上一页旧对话' : '上一页对话' }}
      </button>
      <button
        class="button"
        type="button"
        :disabled="loading || disabled || page >= pages"
        @click="emit('navigate', page + 1)"
      >
        <ChevronRight :size="16" aria-hidden="true" />{{ legacy ? '下一页旧对话' : '下一页对话' }}
      </button>
    </div>
  </div>
</template>
<style scoped>
.record-list {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
}

ul {
  margin: 0;
  padding: 0;
  list-style: none;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}

li {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0 var(--space-3);
  padding: var(--space-1) var(--space-3);
}

li + li {
  border-top: 1px solid var(--border);
}

.record-title {
  min-height: 44px;
  max-width: 100%;
  padding: var(--space-1);
  background: transparent;
  border: 0;
  color: var(--accent);
  font-weight: 650;
  text-align: start;
  overflow-wrap: anywhere;
}

.record-title:hover,
.record-title[aria-expanded='true'] {
  text-decoration: underline;
}

.record-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0 var(--space-3);
  min-width: 0;
  color: var(--text-secondary);
  font-size: 14px;
  overflow-wrap: anywhere;
}
</style>
