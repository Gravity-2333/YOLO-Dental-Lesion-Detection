<script setup lang="ts">
import { defineAsyncComponent } from 'vue'
import CasesPreview from './CasesPreview.vue'
const preview = __APP_MODE__ === 'layout-preview'
const CasesApplication = defineAsyncComponent(() => import('./CasesApplicationPage.vue'))
</script>
<template><CasesPreview v-if="preview" /><CasesApplication v-else /></template>
