<script setup lang="ts">
import { X } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import ConversationRecordList from './ConversationRecordList.vue'
import { useConversationBrowser } from './useConversationBrowser'
import {
  createConversationsApi,
  type LegacyConversationSummary,
  type LegacyConversationDetail,
  type AnyConversationDetail,
} from './conversationsApi'
import ConversationExport from './ConversationExport.vue'
import LegacyConversationRename from './LegacyConversationRename.vue'
import ConversationLifecycleActions from './ConversationLifecycleActions.vue'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  generation: number
  patientId?: string
  keyword: string
  writable?: boolean
  disabled?: boolean
  trashed?: boolean
}>()
const emit = defineEmits<{ lock: [value: boolean] }>()
const renameLocked = ref(false)
const lifecycleLocked = ref(false)
const ownLocked = computed(() => renameLocked.value || lifecycleLocked.value)
const locked = computed(() => ownLocked.value || props.disabled)
watch(ownLocked, (value) => emit('lock', value), { flush: 'sync' })
const api = createConversationsApi(props.client)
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
} = useConversationBrowser<LegacyConversationSummary, LegacyConversationDetail>({
  list: (current, signal) =>
    api.legacyList(props.patientId!, current, props.keyword, signal, props.trashed ?? false),
  read: api.legacyDetail,
  generation: () => props.generation,
  filters: () => [props.patientId, props.keyword, props.trashed],
  available: () => !!props.patientId,
  locked: () => !!locked.value,
  ownLocked: () => ownLocked.value,
})
function changed(value: AnyConversationDetail) {
  if (value.capability === 'legacy_unbound' && value.patient_id === props.patientId) updated(value)
}
</script>
<template>
  <section class="legacy-panel" aria-label="旧版对话记录">
    <h3 ref="listHeading" tabindex="-1">旧版对话</h3>
    <p>使用上方患者与标题筛选。旧记录未绑定检测结果版本，可以阅读、改名和导出。</p>
    <p v-if="!patientId">请先选择患者。未标记患者的旧记录位于个人工作区。</p>
    <button
      class="button"
      type="button"
      :disabled="!patientId || locked"
      :aria-expanded="opened && !!patientId"
      @click="toggle"
    >
      {{ opened && patientId ? '收起旧版对话' : '查看旧版对话' }}
    </button>
    <template v-if="opened && patientId">
      <ConversationRecordList
        legacy
        :items="items"
        :page="page"
        :total="total"
        :loading="loading"
        :error="error"
        :disabled="locked"
        :selected-key="selectedKey"
        :detail-id="detailId"
        @select="select"
        @refresh="load()"
        @navigate="navigate($event, true)"
      />
      <div
        v-if="selected"
        :id="detailId"
        ref="detailAnchor"
        aria-label="所选旧版对话"
        role="region"
        tabindex="-1"
      >
        <button class="button" type="button" :disabled="locked" @click="closeDetail">
          <X :size="16" aria-hidden="true" />关闭旧对话详情
        </button>
        <p v-if="detailLoading" role="status">正在读取旧消息…</p>
        <div v-if="detailError" role="alert" class="button-row">
          <p>{{ detailError }}</p>
          <button class="button" type="button" :disabled="locked" @click="retryDetail">
            {{ detailUnavailable ? '刷新当前页并重新选择' : '重试读取旧消息' }}
          </button>
        </div>
        <article v-if="detail" v-show="!detailLoading" aria-label="旧对话详情">
          <h4>{{ detail.title }}</h4>
          <p>未绑定结果版本 · 患者 {{ detail.patient_id }}</p>
          <ol>
            <li v-for="(message, index) in detail.messages" :key="`${detail.record_key}/${index}`">
              <strong>{{
                { system: '上下文说明', user: '我的提问', assistant: '助手回复' }[message.role]
              }}</strong>
              <p class="message-text">{{ message.content }}</p>
            </li>
          </ol>
          <p v-if="!detail.messages.length">尚无消息。</p>
          <LegacyConversationRename
            :key="detail.record_key"
            :client="client"
            :detail="detail"
            :writable="(writable ?? false) && detail.lifecycle_state !== 'trashed'"
            :disabled="disabled || lifecycleLocked || loading || detailLoading"
            :generation="generation"
            @lock="renameLocked = $event"
            @changed="changed"
            @refresh="navigate(page)"
          />
          <ConversationLifecycleActions
            :key="detail.record_key + '/lifecycle'"
            :client="client"
            :detail="detail"
            :writable="writable ?? false"
            :disabled="disabled || renameLocked || loading || detailLoading"
            :generation="generation"
            @lock="lifecycleLocked = $event"
            @changed="changed"
            @refresh="navigate(page)"
          />
          <ConversationExport :detail="detail" />
        </article>
      </div>
    </template>
  </section>
</template>
<style scoped>
.legacy-panel {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  border-top: 1px solid var(--border);
  padding-top: var(--space-4);
}

.legacy-panel > .button {
  justify-self: start;
}

article {
  margin-block-start: var(--space-2);
  min-width: 0;
}

.message-text {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
