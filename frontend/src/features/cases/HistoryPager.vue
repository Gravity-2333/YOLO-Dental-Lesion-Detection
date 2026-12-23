<script setup lang="ts">
import { ChevronLeft, ChevronRight, RefreshCw } from '@lucide/vue'
import type { HistoryKind } from './historyRecycleApi'

defineProps<{
  kind: HistoryKind
  page: number
  pages: number
  total: number | null
  requestedPage: number
  failed: boolean
  disabled: boolean
}>()
const emit = defineEmits<{ browse: [target: number] }>()
</script>

<template>
  <div class="button-row">
    <span>
      第 {{ total === null ? requestedPage : page }} 页<template v-if="total !== null">
        · 共 {{ total }} {{ kind === 'task' ? '个任务' : '条' }}</template
      >
    </span>
    <template v-if="pages > 1 && !failed">
      <button
        class="button"
        type="button"
        :disabled="disabled || page <= 1"
        @click="emit('browse', page - 1)"
      >
        <ChevronLeft :size="16" aria-hidden="true" />
        {{ kind === 'task' ? '上一页任务' : '上一页旧历史' }}
      </button>
      <button
        class="button"
        type="button"
        :disabled="disabled || page >= pages"
        @click="emit('browse', page + 1)"
      >
        <ChevronRight :size="16" aria-hidden="true" />
        {{ kind === 'task' ? '下一页任务' : '下一页旧历史' }}
      </button>
    </template>
    <button
      v-if="!failed || total !== null"
      class="button"
      type="button"
      :disabled="disabled"
      @click="emit('browse', failed ? requestedPage : page)"
    >
      <RefreshCw :size="16" aria-hidden="true" />
      {{ failed ? `重试第 ${requestedPage} 页` : kind === 'task' ? '刷新任务历史' : '刷新旧历史' }}
    </button>
  </div>
</template>
