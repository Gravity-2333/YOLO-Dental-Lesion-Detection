<script setup lang="ts">
import { defineAsyncComponent } from 'vue'
import WorkbenchPreview from './WorkbenchPreview.vue'
const isPreview = __APP_MODE__ === 'layout-preview'
const WorkbenchApplication = defineAsyncComponent(() => import('./WorkbenchApplicationPage.vue'))
</script>

<template>
  <WorkbenchPreview v-if="isPreview" />
  <WorkbenchApplication v-else />
</template>
