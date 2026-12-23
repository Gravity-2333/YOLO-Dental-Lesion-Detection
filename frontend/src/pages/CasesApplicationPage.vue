<script setup lang="ts">
import { shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSessionStore } from '@/features/session/sessionStore'
import CasesWorkspace from '@/features/cases/CasesWorkspace.vue'
import ReportsPanel from '@/features/reports/ReportsPanel.vue'
import TaskHistoryPanel from '@/features/cases/TaskHistoryPanel.vue'
import LegacyHistoryPanel from '@/features/cases/LegacyHistoryPanel.vue'
import ConversationsPanel from '@/features/chat/ConversationsPanel.vue'
import CasePatientFilter from '@/features/cases/CasePatientFilter.vue'
import { createCasesApi, type Patient } from '@/features/cases/casesApi'
const session = useSessionStore()
const patientsApi = createCasesApi(session.api)
const conversationPatient = shallowRef<Patient | null>(null)
const requestedReport = shallowRef<{ id: string }>()
const route = useRoute()
const router = useRouter()
watch(
  () => route.query.report,
  (id) => {
    requestedReport.value = typeof id === 'string' && id ? { id } : undefined
  },
  { immediate: true },
)
function openReport(id: string) {
  if (route.query.report === id) requestedReport.value = { id }
  else void router.push({ path: route.path, query: { ...route.query, report: id } })
}
function clearReport() {
  if (route.query.report === undefined) return
  const query = { ...route.query }
  delete query.report
  void router.replace({ path: route.path, query })
}
</script>
<template>
  <CasesWorkspace
    :client="session.api"
    :generation="session.state.generation"
    :writable="session.canWrite"
  />
  <ReportsPanel
    :client="session.api"
    :generation="session.state.generation"
    :requested-report="requestedReport"
    :writable="session.canWrite"
    @clear-request="clearReport"
  />
  <TaskHistoryPanel
    :client="session.api"
    :generation="session.state.generation"
    :writable="session.canWrite"
  />
  <LegacyHistoryPanel
    :writable="session.canWrite"
    :client="session.api"
    :generation="session.state.generation"
    @report="openReport"
  />
  <ConversationsPanel
    :client="session.api"
    :generation="session.state.generation"
    :writable="session.canWrite"
    :patient-id="conversationPatient?.patient_id"
  >
    <template #patient-filter>
      <CasePatientFilter
        :generation="session.state.generation"
        :api="patientsApi"
        :selected="conversationPatient"
        subject="对话"
        @select="conversationPatient = $event"
      />
    </template>
  </ConversationsPanel>
</template>
