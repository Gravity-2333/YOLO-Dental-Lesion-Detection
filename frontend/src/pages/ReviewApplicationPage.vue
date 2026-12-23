<script setup lang="ts">
import { computed } from 'vue'
import { useSessionStore } from '@/features/session/sessionStore'
import ReviewWorkspace from '@/features/review/ReviewWorkspace.vue'
import ReviewOutputs from './ReviewOutputs.vue'
const session = useSessionStore()
const access = computed(() => ({
  generation: session.state.generation,
  epoch: session.state.lease?.epoch ?? null,
  canWrite: session.canWrite,
}))
</script>
<template>
  <ReviewWorkspace :client="session.api" :access="access">
    <template #report="state">
      <ReviewOutputs
        :key="`${state.source.task_id}/${state.source.image_id}/${state.source.model_id}`"
        :client="session.api"
        :source="state.source"
        :has-draft="state.hasDraft"
        :writable="session.canWrite"
        :disabled="state.disabled"
        :generation="session.state.generation"
        @lock="state.setLock"
        @submit-review="state.submitReview"
      />
    </template>
  </ReviewWorkspace>
</template>
