<script setup lang="ts">
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import type { ReportRequest } from '@/features/reports/reportsApi'
import { adviceSourceKey } from '@/features/advice/adviceApi'
import AdviceGeneration from '@/features/advice/AdviceGeneration.vue'
import AdviceHistory from '@/features/advice/AdviceHistory.vue'
import ReportExport from '@/features/reports/ReportExport.vue'
import ConversationStart from '@/features/chat/ConversationStart.vue'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  source: Omit<ReportRequest, 'format' | 'advice_id'>
  hasDraft: boolean
  writable: boolean
  disabled: boolean
  generation?: number
}>()
const emit = defineEmits<{ lock: [locked: boolean]; submitReview: [] }>()
const adviceLocked = ref(false)
const reportLocked = ref(false)
const chatLocked = ref(false)
const reportExport = useTemplateRef<InstanceType<typeof ReportExport>>('reportExport')
type AdviceOrigin = 'generated' | 'history'
const selection = ref<{ id: string; origin: AdviceOrigin } | null>(null)
const adviceId = computed(() => selection.value?.id ?? null)
function selectAdvice(origin: AdviceOrigin, id: string | null) {
  if (id) selection.value = { origin, id }
  else if (selection.value?.origin === origin) selection.value = null
}
async function clearAdvice(event: MouseEvent) {
  const followFocus = event.currentTarget === document.activeElement
  selection.value = null
  await nextTick()
  if (followFocus && document.activeElement === document.body) reportExport.value?.focusHeading()
}
const locked = computed(() => adviceLocked.value || reportLocked.value || chatLocked.value)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
watch(
  [() => props.generation, () => adviceSourceKey(props.source)],
  () => {
    selection.value = null
  },
  { flush: 'sync' },
)
</script>
<template>
  <AdviceGeneration
    :client="client"
    :source="source"
    :has-draft="hasDraft"
    :writable="writable"
    :disabled="disabled || reportLocked || chatLocked"
    :selected-id="selection?.origin === 'generated' ? selection.id : null"
    @lock="adviceLocked = $event"
    @select="selectAdvice('generated', $event)"
    @submit-review="emit('submitReview')"
  />
  <AdviceHistory
    :client="client"
    :source="source"
    :generation="generation"
    :disabled="disabled || locked"
    :selected-id="selection?.origin === 'history' ? selection.id : null"
    @select="selectAdvice('history', $event)"
  >
    <template #selected>
      <button class="button" type="button" @click="reportExport?.focusHeading()">
        前往报告导出
      </button>
    </template>
  </AdviceHistory>
  <button
    v-if="adviceId"
    class="button clear-advice"
    type="button"
    :disabled="disabled || locked"
    @click="clearAdvice"
  >
    取消报告建议选择
  </button>
  <ReportExport
    ref="reportExport"
    :client="client"
    :generation="generation"
    :source="source"
    :has-draft="hasDraft"
    :writable="writable"
    :disabled="disabled || adviceLocked || chatLocked"
    :advice-id="adviceId"
    @lock="reportLocked = $event"
    @submit-review="emit('submitReview')"
  />
  <ConversationStart
    :client="client"
    :source="{ ...source, advice_id: adviceId }"
    :has-draft="hasDraft"
    :writable="writable"
    :disabled="disabled || adviceLocked || reportLocked"
    :generation="generation ?? 0"
    @lock="chatLocked = $event"
    @submit-review="emit('submitReview')"
  />
</template>
<style scoped>
.clear-advice {
  margin-top: var(--space-2);
}
</style>
