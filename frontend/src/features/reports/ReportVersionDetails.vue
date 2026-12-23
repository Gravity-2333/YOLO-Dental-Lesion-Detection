<script setup lang="ts">
import { batchImageLabel, reportVersion, type ReportDetail } from './reportsApi'
import ReportIdentifier from './ReportIdentifier.vue'

defineProps<{ report: ReportDetail }>()
</script>
<template>
  <div class="version-details">
    <p>完整报告编号 <ReportIdentifier :value="report.report_id" /></p>
    <p>关联任务 <ReportIdentifier :value="report.task_id" /></p>
    <p v-if="report.image_id">影像 <ReportIdentifier :value="report.image_id" /></p>
    <template v-if="report.target">
      <p>
        {{ report.target.source === 'raw' ? '原始版本' : '正式修订' }}：<ReportIdentifier
          :value="reportVersion(report.target)"
        />
      </p>
      <p v-if="report.advice_id">建议编号 <ReportIdentifier :value="report.advice_id" /></p>
    </template>
    <ul v-if="report.capability === 'batch_version_bound' && report.batch_results?.length">
      <li v-for="item in report.batch_results" :key="`${item.image_id}:${item.model_id}`">
        <div class="model-heading">
          <strong>模型 {{ item.model_id }}</strong>
          <strong v-if="item.stale" class="changed">已有版本差异</strong>
        </div>
        <p>
          {{ batchImageLabel(report, item.image_id) }} <ReportIdentifier :value="item.image_id" />
        </p>
        <p>
          {{ item.target.source === 'raw' ? '原始结果' : '正式修订' }}：<ReportIdentifier
            :value="reportVersion(item.target)"
          />
        </p>
        <p v-if="item.advice_id">建议编号 <ReportIdentifier :value="item.advice_id" /></p>
      </li>
    </ul>
  </div>
</template>
<style scoped>
.version-details,
li {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-1);
  overflow-wrap: anywhere;
}

.version-details {
  margin-block: var(--space-1);
}

p {
  font-size: 14px;
  color: var(--text-secondary);
}

ul {
  margin: 0;
  padding: 0;
}

li {
  border-top: 1px solid var(--border);
  padding-block: var(--space-2);
}

.model-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1) var(--space-3);
}

.changed {
  font-size: 14px;
  color: var(--accent);
}
</style>
