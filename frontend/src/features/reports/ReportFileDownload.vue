<script setup lang="ts">
import { Download } from '@lucide/vue'
import { nextTick, onScopeDispose, ref, useTemplateRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import { createRequestScope } from '@/shared/api/requestScope'
import { asApiFailure } from '@/shared/api/errors'
import {
  canDownloadReport,
  createReportsApi,
  reportDownloadMessage,
  type ReportDetail,
} from './reportsApi'
const props = defineProps<{ client: Pick<ApiClient, 'request'>; report: ReportDetail }>()
const api = createReportsApi(props.client)
const scope = createRequestScope()
const link = ref<HTMLAnchorElement | null>(null)
const prepareButton = useTemplateRef<HTMLButtonElement>('prepareButton')
const cancelButton = useTemplateRef<HTMLButtonElement>('cancelButton')
const url = ref(''),
  error = ref(''),
  cancelled = ref(false),
  loading = ref(false)
function clear() {
  scope.dispose()
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
  error.value = ''
  cancelled.value = false
  loading.value = false
}
function cancel() {
  if (!loading.value) return
  clear()
  cancelled.value = true
  prepareButton.value?.focus()
}
watch([() => props.report.report_id, () => props.report.format, () => props.report.status], clear, {
  flush: 'sync',
})
async function download(event: MouseEvent) {
  if (!canDownloadReport(props.report) || loading.value) return
  const trigger = event.currentTarget
  clear()
  const ticket = scope.begin()
  loading.value = true
  try {
    const blob = ticket.accept(await api.download(props.report, ticket.signal))
    const keepFocus =
      trigger === document.activeElement || cancelButton.value === document.activeElement
    url.value = URL.createObjectURL(blob)
    if (keepFocus) {
      await nextTick()
      if (ticket.isCurrent() && document.activeElement === document.body)
        link.value?.focus({ preventScroll: true })
    }
  } catch (cause) {
    if (ticket.isCurrent()) {
      error.value = reportDownloadMessage(asApiFailure(cause))
      if (cancelButton.value === document.activeElement) prepareButton.value?.focus()
    }
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
onScopeDispose(clear)
</script>
<template>
  <div v-if="canDownloadReport(report)" class="button-row">
    <a
      v-if="url"
      ref="link"
      class="button button-primary"
      :href="url"
      :download="`${report.report_id}.${report.format}`"
    >
      <Download :size="16" aria-hidden="true" />保存 {{ report.format.toUpperCase() }} 文件
    </a>
    <button
      v-else
      ref="prepareButton"
      class="button button-primary"
      type="button"
      :aria-disabled="loading"
      @click="download"
    >
      <Download :size="16" aria-hidden="true" />
      {{
        error
          ? '重试下载'
          : report.capability === 'batch_version_bound'
            ? '准备下载批量报告'
            : '准备下载生成文件'
      }}
    </button>
    <template v-if="loading && !url">
      <span role="status">正在读取报告文件…</span>
      <button ref="cancelButton" type="button" class="button" @click="cancel">取消准备</button>
    </template>
    <span v-if="cancelled" role="status">已取消准备，可重新读取文件。</span>
    <p v-if="error" role="alert">{{ error }}</p>
  </div>
</template>
<style scoped>
button[aria-disabled='true'] {
  opacity: 0.65;
  cursor: wait;
}
</style>
