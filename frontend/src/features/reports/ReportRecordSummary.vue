<script setup lang="ts">
import type { ReportDetail } from './reportsApi'
import ReportVersionDetails from './ReportVersionDetails.vue'

defineProps<{ report: ReportDetail }>()
const statuses: Record<ReportDetail['status'], string> = {
  queued: '排队中',
  running: '生成中',
  succeeded: '已生成',
  failed: '生成失败',
  interrupted: '已中断',
}
</script>
<template>
  <div class="record-heading">
    <strong>
      {{ report.format.toUpperCase() }} ·
      {{
        report.capability === 'legacy_unbound' && report.status === 'succeeded'
          ? '已登记'
          : statuses[report.status]
      }}
    </strong>
    <time class="muted" :datetime="report.created_at"
      >创建于 {{ new Date(report.created_at).toLocaleString() }}</time
    >
  </div>
  <p v-if="report.capability === 'version_bound'">
    模型 {{ report.model_id }}
    <template v-if="report.target">
      · {{ report.target.source === 'raw' ? '未经复核的原始结果' : '正式修订' }}</template
    >
  </p>
  <p v-else-if="report.capability === 'batch_version_bound'">
    批量报告 · {{ report.batch_results?.length ?? 0 }} 份模型结果
  </p>
  <p v-else>旧版报告，未绑定可核对的结果版本。</p>
  <div :id="`report-identity-${report.report_id}`">
    <p>患者 {{ report.patient_id }}</p>
    <details class="record-ids">
      <summary>
        报告编号
        {{ report.report_id.length > 16 ? report.report_id.slice(0, 8) + '…' : report.report_id }}
      </summary>
      <ReportVersionDetails :report="report" />
      <p v-if="report.capability === 'batch_version_bound'">
        文件内逐项列明全批检测、保存以及失败或未完成状态。
      </p>
    </details>
  </div>
  <p v-if="report.stale === true">结果已有新版本，本文件保留生成时的内容。</p>
  <p v-if="report.error_code">错误标识 {{ report.error_code }}</p>
</template>
<style scoped>
.record-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1) var(--space-3);
}

.record-ids summary {
  width: fit-content;
  max-width: 100%;
  padding-block: var(--space-2);
  color: var(--text-secondary);
  cursor: pointer;
}

.record-ids[open] {
  padding-bottom: var(--space-2);
}
</style>
