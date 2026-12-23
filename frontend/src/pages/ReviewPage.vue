<script setup lang="ts">
import { defineAsyncComponent } from 'vue'
import ReviewPreview from './ReviewPreview.vue'
const preview = __APP_MODE__ === 'layout-preview'
const ReviewApplication = defineAsyncComponent(() => import('./ReviewApplicationPage.vue'))
</script>
<template><ReviewPreview v-if="preview" /><ReviewApplication v-else /></template>
