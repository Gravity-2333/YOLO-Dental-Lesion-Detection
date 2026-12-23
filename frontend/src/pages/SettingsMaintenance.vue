<script setup lang="ts">
import { useSessionStore } from '@/features/session/sessionStore'
import MaintenanceStatusPanel from '@/features/settings/MaintenanceStatusPanel.vue'
const session = useSessionStore()
</script>
<template>
  <MaintenanceStatusPanel :client="session.api" :generation="session.state.generation" />
</template>
