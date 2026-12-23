<script setup lang="ts">
import { FolderOpen, RefreshCw } from '@lucide/vue'
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { readFailureMessage, type ApiFailure } from '@/shared/api/errors'
import { reportVersion, type ReportDetail } from './reportsApi'
import ReportIdentifier from './ReportIdentifier.vue'
import ReportVersionDetails from './ReportVersionDetails.vue'
const props = defineProps<{
  reportId: string
  detail: ReportDetail | null
  checking: boolean
  error: ApiFailure | null
  versionChanged?: boolean
  selectedAdviceId?: string | null
  hasDraft?: boolean
}>()
const emit = defineEmits<{ refresh: [] }>()
const adviceChanged = computed(
  () =>
    props.detail?.capability === 'version_bound' &&
    !props.versionChanged &&
    (props.detail.advice_id ?? null) !== (props.selectedAdviceId ?? null),
)
function adviceLabel(id: string) {
  const other = props.detail?.advice_id
  return other && other.slice(0, 8) === props.selectedAdviceId?.slice(0, 8) ? id : id.slice(0, 8)
}
const statusText: Record<ReportDetail['status'], string> = {
  queued: '报告已排队，离开页面后会继续生成。',
  running: '报告正在生成，离开页面后会继续。',
  succeeded: '报告已生成，可下载。',
  failed: '报告生成失败，可重新发起导出。',
  interrupted: '报告生成已中断，可重新发起导出。',
}
</script>
<template>
  <div class="job-status">
    <p role="status">
      <strong>{{
        error
          ? '报告已受理，最新状态待核对。'
          : detail
            ? statusText[detail.status]
            : '报告请求已受理。'
      }}</strong>
    </p>
    <p v-if="detail?.target">
      {{ detail.model_id }} ·
      {{ detail.target.source === 'reviewed' ? '正式修订' : '未经复核的原始结果' }}
      {{ reportVersion(detail.target).slice(0, 8) }}
      · {{ detail.format.toUpperCase() }} ·
      <template v-if="detail.advice_id && detail.format === 'png'">建议见图片元数据</template>
      <template v-else>{{ detail.advice_id ? '含辅助建议' : '未包含建议' }}</template>
    </p>
    <p v-else-if="detail?.capability === 'batch_version_bound'">
      已选 {{ detail.batch_results?.length }} 份模型结果 · {{ detail.format.toUpperCase() }}
    </p>
    <div
      v-if="versionChanged || detail?.stale || hasDraft || adviceChanged"
      class="version-notice"
      role="status"
    >
      <p v-if="versionChanged || detail?.stale">
        <strong>本次导出与当前结果有版本差异。</strong>
        <template v-if="detail?.status === 'succeeded'">下载的文件保留生成时的版本。</template>
        <template v-if="detail?.capability === 'batch_version_bound'"
          >展开下方编号与版本可核对具体条目。</template
        >
      </p>
      <template v-if="adviceChanged">
        <p class="advice-change">
          <strong>建议选择已更改。</strong>
          <span v-if="detail?.status === 'succeeded'">原文件未变。</span>
        </p>
        <p>
          本次报告 · {{ detail?.advice_id ? '建议 ' + adviceLabel(detail.advice_id) : '未附建议' }}
        </p>
        <p>
          下次导出 · {{ selectedAdviceId ? '建议 ' + adviceLabel(selectedAdviceId) : '不附建议' }}
        </p>
      </template>
      <p v-if="hasDraft">本次导出不包含当前未提交的草稿。</p>
    </div>
    <details>
      <summary>查看报告编号与版本</summary>
      <ReportVersionDetails v-if="detail" :report="detail" />
      <p v-else>报告编号 <ReportIdentifier :value="reportId" /></p>
      <p v-if="adviceChanged && selectedAdviceId" class="next-advice">
        下次导出的建议编号 <ReportIdentifier :value="selectedAdviceId" />
      </p>
      <p v-if="detail?.error_code">错误标识 {{ detail.error_code }}</p>
    </details>
    <p v-if="error" role="alert">读取最新报告状态失败。{{ readFailureMessage(error) }}</p>
    <div class="button-row">
      <RouterLink class="button" :to="{ path: '/cases', query: { report: reportId } }">
        <FolderOpen :size="16" aria-hidden="true" />查看这份报告记录
      </RouterLink>
      <button
        v-if="error || !detail || detail.status === 'queued' || detail.status === 'running'"
        class="button"
        type="button"
        :disabled="checking"
        @click="emit('refresh')"
      >
        <RefreshCw :size="16" aria-hidden="true" />查询生成状态
      </button>
    </div>
  </div>
</template>
<style scoped>
.job-status {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  overflow-wrap: anywhere;
}

.version-notice {
  padding: var(--space-3);
  color: var(--notice-text);
  background: var(--notice-bg);
  border-left: 3px solid var(--accent);
  border-radius: var(--radius-md);
}

.advice-change {
  display: flex;
  flex-wrap: wrap;
}

.next-advice {
  font-size: 14px;
  color: var(--text-secondary);
}

summary {
  cursor: pointer;
  width: fit-content;
  max-width: 100%;
  padding-block: var(--space-2);
  color: var(--text-secondary);
}
</style>
