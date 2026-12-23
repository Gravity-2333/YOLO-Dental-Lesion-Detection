<script setup lang="ts">
import { computed, nextTick, useTemplateRef } from 'vue'
import type { ApiFailure } from '@/shared/api/errors'
import type { DetectionOptions } from './detectionOptions'
import { rejectedDetectionConfiguration } from './useWriteCommand'

const props = defineProps<{ error: ApiFailure; disabled: boolean; needsModelCheck: boolean }>()
const device = defineModel<DetectionOptions['device']>('device', { required: true })
const rejection = computed(() =>
  rejectedDetectionConfiguration(props.error) ? props.error.code : null,
)
const feedback = useTemplateRef<HTMLElement>('feedback')
async function useCpu() {
  if (props.disabled) return
  device.value = 'cpu'
  await nextTick()
  feedback.value?.focus({ preventScroll: true })
}
</script>
<template>
  <div v-if="rejection === 'cuda_unavailable'" class="button-row">
    <template v-if="device === 'cuda'">
      <p role="alert">{{ error.message }}</p>
      <button class="button" type="button" :disabled="disabled" @click="useCpu">改用 CPU</button>
    </template>
    <p v-else ref="feedback" role="status" tabindex="-1">
      当前设备已选{{ device === 'cpu' ? ' CPU' : '自动' }}，核对后可重新提交。
    </p>
  </div>
  <div v-else-if="rejection === 'model_unavailable'">
    <p v-if="needsModelCheck" role="alert">上次提交时所选模型不可用。请重新核对模型后提交。</p>
    <p v-else role="status">模型列表已更新，请核对所选模型后提交。</p>
    <slot v-if="needsModelCheck" name="model-action" />
  </div>
  <p v-else role="alert">{{ error.message }}</p>
</template>
