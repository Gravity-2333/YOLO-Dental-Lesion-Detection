<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterView } from 'vue-router'
import AppShell from './AppShell.vue'
import { useSessionStore } from '@/features/session/sessionStore'
import SessionEntry from '@/features/session/SessionEntry.vue'
import SessionProfile from '@/features/session/SessionProfile.vue'
import SessionPermissions from '@/features/session/SessionPermissions.vue'
import { provideQuestionDrafts } from '@/features/chat/questionDrafts'
import { provideTitleDrafts } from '@/features/chat/conversationTitleDrafts'

const session = useSessionStore()
const clearQuestionDrafts = provideQuestionDrafts()
const clearTitleDrafts = provideTitleDrafts()
const workspaceReady = ref(false)
watch(
  () => [session.state.phase, session.state.pending],
  () => {
    if (session.state.phase !== 'signed-in' || session.state.pending === 'logout') {
      clearQuestionDrafts()
      clearTitleDrafts()
      workspaceReady.value = false
    } else if (session.state.pending !== 'initialize' && session.state.pending !== 'login')
      workspaceReady.value = true
  },
  { immediate: true, flush: 'sync' },
)
onMounted(() => session.startLifecycle())
onBeforeUnmount(() => session.$dispose())
</script>

<template>
  <SessionEntry v-if="!workspaceReady" />
  <AppShell v-else>
    <template #session-controls><SessionProfile /></template>
    <template #workspace-status><SessionPermissions /></template>
    <RouterView />
  </AppShell>
</template>
