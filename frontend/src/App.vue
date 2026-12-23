<script setup lang="ts">
import { RouterView } from 'vue-router'
import { defineAsyncComponent, onErrorCaptured, ref } from 'vue'
import AppShell from './app/AppShell.vue'
import AppFailure from './app/AppFailure.vue'
const failed = ref(false)
onErrorCaptured(() => {
  failed.value = true
  return false
})
const isPreview = __APP_MODE__ === 'layout-preview'
const ApplicationRoot = defineAsyncComponent(() => import('./app/ApplicationRoot.vue'))
</script>

<template>
  <AppFailure v-if="failed" />
  <AppShell v-else-if="isPreview">
    <RouterView />
  </AppShell>
  <ApplicationRoot v-else />
</template>
