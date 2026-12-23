<script setup lang="ts">
import { useSessionStore } from '@/features/session/sessionStore'
import { createDetectionApi } from '@/features/detection/detectionApi'
import DetectionPreferencesPanel from '@/features/settings/DetectionPreferencesPanel.vue'
const session = useSessionStore()
const api = createDetectionApi(session.api)
</script>
<template>
  <DetectionPreferencesPanel
    :client="session.api"
    :writable="session.canWrite"
    :generation="session.state.generation"
    :load-models="api.models"
  />
</template>
