<script setup lang="ts">
import { onScopeDispose, ref, shallowRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { decodeSchema } from '@/shared/api/decodeSchema'
import { invalidResponse } from '@/shared/api/validation'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
import { canKeepHistorySnapshot, historyReadMessage } from './taskHistoryApi'
const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  recordKey: string
  refreshVersion: number
}>()
const emit = defineEmits<{ report: [id: string] }>()
const detail = shallowRef<components['schemas']['LegacyHistoryDetail'] | null>(null)
const error = shallowRef<ApiFailure | null>(null)
const loading = ref(false)
const scope = createRequestScope()
async function load() {
  const ticket = scope.begin()
  loading.value = true
  error.value = null
  try {
    if (!/^[a-f0-9]{64}$/.test(props.recordKey)) return invalidResponse()
    const result = await props.client.request(`/history/legacy/${props.recordKey}`, {
      signal: ticket.signal,
      decode(value) {
        const decoded = decodeSchema('LegacyHistoryDetail', value)
        return decoded.record_key === props.recordKey ? decoded : invalidResponse()
      },
    })
    detail.value = ticket.accept(result)
  } catch (cause) {
    if (!ticket.isCurrent()) return
    error.value = asApiFailure(cause)
    if (!canKeepHistorySnapshot(error.value)) detail.value = null
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
watch(() => props.refreshVersion, load, { immediate: true })
onScopeDispose(() => scope.dispose())
</script>
<template>
  <section aria-label="旧历史明细">
    <p v-if="loading" role="status">正在读取旧检测明细…</p>
    <div v-if="error" role="alert">
      <p>
        旧检测明细读取失败。{{ historyReadMessage(error) }}
        <template v-if="detail">下方保留上次读取的明细。</template>
        <template v-else-if="error.status === 404">请刷新旧历史列表。</template>
      </p>
      <button class="button" type="button" :disabled="loading" @click="load">重试明细读取</button>
    </div>
    <template v-if="detail">
      <p v-if="detail.quality_text">当时的影像质量提示：{{ detail.quality_text }}</p>
      <section v-for="(group, index) in detail.models" :key="index">
        <h4>{{ group.model || '未记录模型名称' }}</h4>
        <ul v-if="group.detections.length">
          <li v-for="(detection, ordinal) in group.detections" :key="ordinal">
            <p>
              {{ ordinal + 1 }}. {{ detection.category || '未记录类别' }} · 原置信度
              {{ detection.confidence || '未记录' }} · {{ detection.level }}
            </p>
            <p>
              原坐标（x1, y1, x2, y2）：{{
                detection.coordinates.map((value) => value || '未记录').join(', ')
              }}
            </p>
            <p v-if="detection.region">{{ detection.region }}</p>
            <p v-if="detection.explanation">{{ detection.explanation }}</p>
          </li>
        </ul>
        <p v-else>此模型没有保存检测框明细。</p>
      </section>
      <p v-if="detail.report_ids?.length">已登记关联报告：{{ detail.report_ids.join('、') }}。</p>
      <div v-if="detail.report_ids?.length">
        <button
          v-for="id in detail.report_ids"
          :key="id"
          class="button"
          type="button"
          @click="emit('report', id)"
        >
          查看关联报告 {{ id }}
        </button>
      </div>
      <p v-else-if="detail.report_reference_present">
        旧记录含报告引用，但未匹配到同一患者和任务的受管报告；暂不能从此记录下载。
      </p>
      <p v-else>此记录未保存报告引用。</p>
      <p class="muted">以上为历史保存值，不重算置信度，不转换为当前复核结果。</p>
    </template>
  </section>
</template>
