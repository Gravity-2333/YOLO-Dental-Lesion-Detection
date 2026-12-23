<script setup lang="ts">
import { FolderOpen, RefreshCw } from '@lucide/vue'
import { onScopeDispose, shallowRef, ref, useId, watch } from 'vue'
import type { CaseDetail, DetectionApi } from './detectionApi'
import { createRequestScope } from '@/shared/api/requestScope'
import {
  asApiFailure,
  canKeepReadSnapshot,
  readFailureMessage,
  type ApiFailure,
} from '@/shared/api/errors'

const props = defineProps<{ api: DetectionApi; caseId: string; revisions: string }>()
const panelId = useId()
const expanded = ref(false)
const detail = shallowRef<CaseDetail | null>(null)
const error = shallowRef<ApiFailure | null>(null)
const loading = ref(false)
const scope = createRequestScope()
async function load() {
  const ticket = scope.begin()
  error.value = null
  loading.value = true
  try {
    detail.value = ticket.accept(await props.api.case(props.caseId, ticket.signal))
  } catch (failure) {
    if (ticket.isCurrent()) {
      error.value = asApiFailure(failure)
      if (!canKeepReadSnapshot(error.value)) detail.value = null
    }
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
function toggle() {
  expanded.value = !expanded.value
  if (expanded.value) {
    void load()
  } else {
    scope.dispose()
    detail.value = null
    error.value = null
    loading.value = false
  }
}
watch(
  () => props.revisions,
  () => {
    if (expanded.value) void load()
  },
)
onScopeDispose(() => scope.dispose())
</script>

<template>
  <div class="saved-case">
    <div class="button-row">
      <button
        class="button"
        type="button"
        :aria-expanded="expanded"
        :aria-controls="panelId"
        @click="toggle"
      >
        <FolderOpen :size="16" aria-hidden="true" />
        {{ expanded ? '收起病例快照' : '重开已保存病例' }}
      </button>
      <button
        v-if="expanded"
        class="button"
        type="button"
        :aria-disabled="loading"
        @click="!loading && load()"
      >
        <RefreshCw :size="16" aria-hidden="true" />{{ error ? '重试读取病例' : '刷新病例快照' }}
      </button>
    </div>
    <section v-show="expanded" :id="panelId" class="snapshot-summary" aria-label="已保存病例快照">
      <p v-if="loading" role="status">
        {{ detail ? '正在刷新，暂时显示上次读取的病例快照。' : '正在读取病例…' }}
      </p>
      <p v-else-if="error" role="alert">
        {{ readFailureMessage(error) }}<span v-if="detail">仍显示上次读取的病例快照。</span>
      </p>
      <template v-if="detail">
        <h3>{{ detail.title || '未命名病例' }}</h3>
        <p>病例 {{ detail.case_id }}</p>
        <p>患者 {{ detail.patient_id }} · {{ new Date(detail.created_at).toLocaleString() }}</p>
        <p v-if="detail.note" class="case-note">{{ detail.note }}</p>
        <ul>
          <li v-for="model in detail.models" :key="model.model_id">
            {{ model.display_name }} · 正式修订 {{ model.revision_id ?? '无' }}
          </li>
        </ul>
        <p class="muted">这里显示保存时的病例内容。可在任务中切换影像和模型。</p>
      </template>
    </section>
  </div>
</template>

<style scoped>
.saved-case {
  display: grid;
  gap: var(--space-3);
}

.snapshot-summary {
  display: grid;
  gap: var(--space-2);
  font-size: 14px;
  overflow-wrap: anywhere;
}

ul {
  padding-left: var(--space-5);
}

.case-note {
  white-space: pre-wrap;
}
</style>
