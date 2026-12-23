<script setup lang="ts">
import { Eye, RefreshCw } from '@lucide/vue'
import { RouterLink } from 'vue-router'
import { historyReadMessage, type HistoryTask } from './taskHistoryApi'
import type { ApiFailure } from '@/shared/api/errors'
import { taskStatuses as status, persistenceStatuses as persistence } from './taskHistoryLabels'
import { partialCaseStatus } from '@/shared/taskCaseStatus'
defineProps<{
  task: HistoryTask
  loading: boolean
  ready: boolean
  error: ApiFailure | null
  disabled: boolean
}>()
const emit = defineEmits<{ refresh: [] }>()
</script>
<template>
  <article class="history-detail" aria-label="历史任务详情">
    <div class="detail-heading">
      <h3>任务详情</h3>
      <button class="button" type="button" :disabled="loading || disabled" @click="emit('refresh')">
        <RefreshCw :size="16" aria-hidden="true" />{{ error ? '重试任务详情' : '查询任务最新状态' }}
      </button>
    </div>
    <p v-if="loading" role="status">正在核对任务最新状态…</p>
    <p v-if="error" role="alert">
      任务详情读取失败。{{ historyReadMessage(error)
      }}{{ ready ? ' 下方保留上次读取的结果。' : '' }}
    </p>
    <template v-if="ready">
      <p class="muted">执行设备 · {{ task.resolved_device ?? '未记录' }}</p>
      <ul v-if="task.items.length">
        <li v-for="item in task.items" :key="item.ordinal">
          <p>
            <strong>影像 {{ item.ordinal + 1 }}</strong> · {{ status[item.status] }} ·
            {{ partialCaseStatus(item)?.label ?? persistence[item.persistence_status] }}
          </p>
          <p v-if="item.error_code">错误标识：{{ item.error_code }}</p>
          <p v-if="item.result_refs?.case_id">病例 {{ item.result_refs.case_id }}</p>
          <template v-if="item.image_id && item.result_refs?.models?.length">
            <div
              v-for="model in item.result_refs.models"
              :key="model.model_id"
              class="model-result"
            >
              <p>
                模型 {{ model.model_id }} · {{ model.revision_id ? '已有正式修订' : '原始结果' }}
              </p>
              <RouterLink
                class="button"
                :aria-label="`查看影像 ${item.ordinal + 1} 的 ${model.model_id} 模型结果`"
                :to="{
                  path: '/review',
                  query: {
                    patient: task.patient_id,
                    task: task.task_id,
                    image: item.image_id,
                    model: model.model_id,
                    raw: model.raw_version,
                  },
                }"
                ><Eye :size="16" aria-hidden="true" />查看此模型结果</RouterLink
              >
            </div>
          </template>
          <p v-else class="muted">此影像尚无可打开的模型结果。</p>
        </li>
      </ul>
      <p v-else class="muted">此任务没有记录影像明细。</p>
      <p v-if="task.items.length" class="muted">
        打开模型结果可查看已有预测及复核草稿。编辑需要相应权限。
      </p>
    </template>
  </article>
</template>
<style scoped>
.history-detail {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  margin-top: var(--space-3);
  padding: var(--space-4);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--page-bg);
}

.detail-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
}

.history-detail [role='alert'] {
  color: var(--notice-text);
  padding: var(--space-2);
  background: var(--notice-bg);
  border: 1px solid var(--notice-border);
  border-radius: var(--radius-md);
}

ul {
  list-style: none;
  padding: 0;
}

li {
  padding-block: var(--space-3);
  border-bottom: 1px solid var(--border);
}

li:last-child {
  border-bottom: 0;
}

.model-result {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
  margin-top: var(--space-2);
}

.model-result p {
  flex: 0 1 19rem;
}
</style>
