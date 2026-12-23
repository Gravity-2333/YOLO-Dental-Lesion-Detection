<script setup lang="ts">
import { RefreshCw, Trash2 } from '@lucide/vue'
import { RouterLink } from 'vue-router'
import type { CaseLocation } from './casesApi'

defineProps<{
  caseId: string
  location: CaseLocation | 'checking'
  disabled: boolean
}>()
defineEmits<{ recheck: [] }>()
</script>

<template>
  <p v-if="location === 'checking'" role="status">正在核对病例状态…</p>
  <div v-else-if="location !== 'active'" class="case-access">
    <p v-if="location === 'trashed'" role="status">病例已在回收站。恢复后可继续编辑和保存。</p>
    <p v-else role="alert">暂时无法确认病例是否在档，当前仅可查看。</p>
    <div class="button-row">
      <RouterLink
        v-if="location === 'trashed' && !disabled"
        class="button"
        :to="{ path: '/cases', state: { recycledCaseId: caseId } }"
      >
        <Trash2 :size="16" aria-hidden="true" />在回收站查看此病例
      </RouterLink>
      <button class="button" type="button" :disabled="disabled" @click="$emit('recheck')">
        <RefreshCw :size="16" aria-hidden="true" />重新核对病例状态
      </button>
    </div>
  </div>
</template>

<style scoped>
.case-access {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
  background: var(--notice-bg);
  color: var(--notice-text);
  border-radius: var(--radius-md);
}
</style>
