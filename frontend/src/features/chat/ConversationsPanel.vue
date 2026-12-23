<script setup lang="ts">
import { Search, X } from '@lucide/vue'
import { computed, onScopeDispose, ref, useTemplateRef } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import type { ApiClient } from '@/shared/api/client'
import ConversationRecordDetails from './ConversationRecordDetails.vue'
import LegacyConversationsPanel from './LegacyConversationsPanel.vue'
import ConversationRecordList from './ConversationRecordList.vue'
import { useConversationBrowser } from './useConversationBrowser'
import {
  createConversationsApi,
  type ConversationSummary,
  type ConversationDetail,
} from './conversationsApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  generation: number
  patientId?: string
  writable?: boolean
}>()
const api = createConversationsApi(props.client)
const recordLocked = ref(false),
  legacyLocked = ref(false)
const renameLocked = computed(() => recordLocked.value || legacyLocked.value)
const showTrashed = ref(false)
onBeforeRouteLeave(() => !renameLocked.value)
onBeforeRouteUpdate(() => !renameLocked.value)
function warnUnload(event: BeforeUnloadEvent) {
  if (!renameLocked.value) return
  event.preventDefault()
  event.returnValue = ''
}
window.addEventListener('beforeunload', warnUnload)
onScopeDispose(() => window.removeEventListener('beforeunload', warnUnload))
const keywordInput = ref(''),
  keyword = ref('')
const searchInput = useTemplateRef<HTMLInputElement>('searchInput')
const {
  opened,
  page,
  total,
  items,
  loading,
  error,
  selected,
  selectedKey,
  detail,
  detailLoading,
  detailError,
  detailUnavailable,
  detailId,
  load,
  navigate,
  toggle,
  select,
  closeDetail,
  retryDetail,
  updated,
} = useConversationBrowser<ConversationSummary, ConversationDetail>({
  list: (current, signal) =>
    api.list(current, props.patientId, signal, keyword.value, showTrashed.value),
  read: api.detail,
  generation: () => props.generation,
  filters: () => [props.patientId, keyword.value, showTrashed.value],
  available: () => true,
  locked: () => renameLocked.value,
  ownLocked: () => recordLocked.value,
})
function search() {
  if (renameLocked.value) return
  keywordInput.value = keywordInput.value.trim()
  if (keywordInput.value === keyword.value) void load()
  else keyword.value = keywordInput.value
}
function clearSearch() {
  keywordInput.value = ''
  search()
  searchInput.value?.focus()
}
</script>
<template>
  <section class="conversations-panel" aria-label="已保存的结果对话">
    <h2 ref="listHeading" tabindex="-1">结果对话记录</h2>
    <button
      class="button toggle"
      type="button"
      :disabled="renameLocked"
      :aria-expanded="opened"
      @click="toggle"
    >
      {{ opened ? '收起对话记录' : '查看对话记录' }}
    </button>
    <template v-if="opened">
      <p>每段对话都对应创建时的结果版本。旧版对话在下方单独列出。</p>
      <label
        ><input
          v-model="showTrashed"
          type="checkbox"
          :disabled="renameLocked"
        />查看已回收对话</label
      >
      <fieldset :disabled="renameLocked"><slot name="patient-filter" /></fieldset>
      <form class="search-form" @submit.prevent="search">
        <label
          >搜索对话标题<input
            ref="searchInput"
            v-model="keywordInput"
            maxlength="200"
            type="search"
            :disabled="renameLocked"
        /></label>
        <button class="button" type="submit" :disabled="renameLocked">
          <Search :size="16" aria-hidden="true" />搜索对话
        </button>
        <button
          v-if="keyword || keywordInput"
          class="button"
          type="button"
          :disabled="renameLocked"
          @click="clearSearch"
        >
          <X :size="16" aria-hidden="true" />清除标题筛选
        </button>
      </form>
      <ConversationRecordList
        :items="items"
        :page="page"
        :total="total"
        :loading="loading"
        :error="error"
        :disabled="renameLocked"
        :selected-key="selectedKey"
        :detail-id="detailId"
        :patient-filtered="!!patientId"
        @select="select"
        @refresh="load()"
        @navigate="navigate($event, true)"
      />
      <div
        v-if="selected"
        :id="detailId"
        ref="detailAnchor"
        class="selected-conversation"
        role="region"
        aria-label="所选结果对话"
        tabindex="-1"
      >
        <button class="button" type="button" :disabled="renameLocked" @click="closeDetail">
          <X :size="16" aria-hidden="true" />关闭对话详情
        </button>
        <p v-if="detailLoading" role="status">正在读取消息…</p>
        <div v-if="detailError" role="alert" class="button-row">
          <p>{{ detailError }}</p>
          <button class="button" type="button" :disabled="renameLocked" @click="retryDetail">
            {{ detailUnavailable ? '刷新当前页并重新选择' : '重试读取消息' }}
          </button>
        </div>
        <ConversationRecordDetails
          v-if="detail"
          v-show="!detailLoading"
          :client="client"
          :detail="detail"
          :writable="writable ?? false"
          :disabled="legacyLocked || loading || detailLoading"
          :generation="generation"
          @lock="recordLocked = $event"
          @changed="updated"
          @refresh="navigate(page)"
        />
      </div>
      <LegacyConversationsPanel
        :client="client"
        :generation="generation"
        :patient-id="patientId"
        :keyword="keyword"
        :trashed="showTrashed"
        :writable="writable ?? false"
        :disabled="recordLocked"
        @lock="legacyLocked = $event"
      />
    </template>
  </section>
</template>
<style scoped>
.conversations-panel {
  min-width: 0;
  display: grid;
  gap: var(--space-3);
  margin-block: var(--space-4);
  padding: var(--space-4);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  overflow-wrap: anywhere;
}

fieldset {
  border: 0;
  padding: 0;
  margin: 0;
  min-width: 0;
}

.toggle {
  justify-self: start;
}

.search-form {
  display: flex;
  align-items: end;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.search-form label {
  display: grid;
  gap: var(--space-1);
  width: min(100%, 20rem);
}

.search-form .button {
  padding-inline: var(--space-3);
}

.search-form input {
  min-width: 0;
  width: 100%;
  min-height: 44px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text-primary);
}

.selected-conversation {
  display: grid;
  gap: var(--space-3);
  justify-items: start;
  min-width: 0;
}

.selected-conversation > article {
  width: 100%;
  min-width: 0;
}
</style>
