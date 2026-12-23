<script setup lang="ts">
import { ref } from 'vue'
import { useSessionStore } from '@/features/session/sessionStore'
import { createDetectionApi } from '@/features/detection/detectionApi'
import DetectionWorkspace from '@/features/detection/DetectionWorkspace.vue'
import BatchReportExport from '@/features/reports/BatchReportExport.vue'
import AdviceHistory from '@/features/advice/AdviceHistory.vue'
import { createBatchExportOptions } from '@/features/review/batchExportOptions'
import { createSettingsApi } from '@/features/settings/settingsApi'
import { ApiFailure } from '@/shared/api/errors'

const session = useSessionStore()
const api = createDetectionApi(session.api)
const loadOptions = createBatchExportOptions(session.api)
const batchLocked = ref(false)
const settings = createSettingsApi(session.api)
async function loadPreferences(signal?: AbortSignal) {
  const generation = session.state.generation
  const result = await settings.detail(signal)
  if (generation !== session.state.generation)
    throw new ApiFailure('cancelled', 'request_cancelled')
  return result
}
</script>

<template>
  <DetectionWorkspace
    :api="api"
    :writable="session.canWrite"
    :generation="session.state.generation"
    :external-locked="batchLocked"
    :load-preferences="loadPreferences"
  >
    <template #batchExport="state">
      <BatchReportExport
        :key="state.task.task_id"
        :client="session.api"
        :task="state.task"
        :position="state.position"
        :writable="session.canWrite"
        :disabled="state.disabled"
        :generation="session.state.generation"
        :load-options="loadOptions"
        @lock="batchLocked = $event"
      >
        <template #advice="selection">
          <AdviceHistory
            :client="session.api"
            :source="selection.source"
            :generation="session.state.generation"
            :disabled="selection.disabled"
            :selected-id="selection.selectedId"
            @select="selection.select"
          />
        </template>
      </BatchReportExport>
    </template>
  </DetectionWorkspace>
</template>
