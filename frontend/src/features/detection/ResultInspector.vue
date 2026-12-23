<script setup lang="ts">
import { RefreshCw } from '@lucide/vue'
import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import type { DetectionApi, TaskModel } from './detectionApi'
import type { components } from '@/shared/api/generated/schema'
import { createRequestScope } from '@/shared/api/requestScope'
import {
  asApiFailure,
  canKeepReadSnapshot,
  readFailureMessage,
  type ApiFailure,
} from '@/shared/api/errors'
import { invalidResponse } from '@/shared/api/validation'

const props = defineProps<{
  api: DetectionApi
  taskId: string | null
  imageId: string | null
  imageNumber: number | null
  model: TaskModel | null
  generation?: number
}>()
const raw = shallowRef<components['schemas']['RawResult'] | null>(null)
const formal = shallowRef<components['schemas']['FormalResult'] | null>(null)
const error = shallowRef<ApiFailure | null>(null)
const loading = ref(false)
const mode = ref<'raw' | 'formal'>('raw')
const scope = createRequestScope()
const rows = computed(() =>
  mode.value === 'formal'
    ? (formal.value?.boxes.map((box) => ({
        id: box.box_id,
        category: box.category,
        included: box.included,
        confirmed: box.confirmed,
        rectangle: box.rectangle,
        confidence:
          box.source === 'model'
            ? (raw.value?.predictions.find((prediction) => prediction.raw_box_id === box.raw_box_id)
                ?.confidence ?? null)
            : null,
        source: box.source,
      })) ?? [])
    : (raw.value?.predictions.map((box) => ({
        id: box.raw_box_id,
        category: box.category,
        included: true,
        confirmed: false,
        rectangle: box,
        confidence: box.confidence,
        source: 'model',
      })) ?? []),
)
async function load(reset = false) {
  const ticket = scope.begin()
  if (reset) {
    raw.value = null
    formal.value = null
    mode.value = 'raw'
  }
  error.value = null
  const { taskId, imageId, model } = props
  loading.value = taskId !== null && imageId !== null && model !== null
  if (!taskId || !imageId || !model) return
  let rawVerified = false
  try {
    const original = ticket.accept(
      await props.api.raw(taskId, imageId, model.model_id, ticket.signal),
    )
    if (original.raw_version !== model.raw_version) return invalidResponse()
    raw.value = original
    rawVerified = true
    try {
      const result = ticket.accept(
        await props.api.formal(taskId, imageId, model.model_id, ticket.signal),
      )
      if (result.revision.raw_version !== original.raw_version) return invalidResponse()
      formal.value = result
    } catch (failure) {
      const known = asApiFailure(failure)
      if (known.code !== 'resource_not_found') throw failure
      if (ticket.isCurrent()) {
        formal.value = null
        mode.value = 'raw'
      }
    }
  } catch (failure) {
    if (!ticket.isCurrent()) return
    const cause = asApiFailure(failure)
    if (!canKeepReadSnapshot(cause)) {
      if (!rawVerified) raw.value = null
      formal.value = null
      mode.value = 'raw'
    }
    error.value = cause
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
watch(
  [
    () => props.taskId,
    () => props.imageId,
    () => props.model?.model_id,
    () => props.model?.raw_version,
    () => props.model?.revision_id,
    () => props.generation,
  ],
  (current, previous) => {
    const differentResult = current.slice(0, 4).some((value, index) => value !== previous[index])
    void load(differentResult)
  },
  { immediate: true },
)
onScopeDispose(() => scope.dispose())
</script>

<template>
  <section class="panel result-panel" aria-label="结果明细">
    <div class="panel-heading">
      <h2>结果明细</h2>
      <button
        v-if="model"
        class="button"
        type="button"
        :aria-disabled="loading"
        @click="!loading && load()"
      >
        <RefreshCw :size="16" aria-hidden="true" />{{ error ? '重新读取结果' : '刷新明细' }}
      </button>
    </div>
    <div class="result-content">
      <div class="button-row">
        <button class="button" type="button" :aria-pressed="mode === 'raw'" @click="mode = 'raw'">
          原始预测
        </button>
        <button
          class="button"
          type="button"
          :aria-pressed="mode === 'formal'"
          :disabled="!formal"
          @click="mode = 'formal'"
        >
          当前正式版本
        </button>
      </div>
      <p v-if="imageNumber && model" class="result-identity muted">
        影像 {{ imageNumber }} · {{ model.model_id
        }}<template v-if="mode === 'formal' ? formal : raw"> · {{ rows.length }} 个框</template>
      </p>
      <p v-if="loading" role="status">
        {{ mode === 'formal' && formal ? '正在刷新，暂时显示已读取的正式版本。' : '正在读取结果…' }}
      </p>
      <p v-if="error" role="alert">
        {{ readFailureMessage(error) }}
        <span v-if="mode === 'formal' && formal">仍显示上次读取的正式版本。</span>
        <span v-else-if="raw">可查看已读取的原始预测。</span>
      </p>
      <details v-if="mode === 'formal' && formal" class="revision-details">
        <summary>查看正式版本编号</summary>
        <code>{{ formal.revision.revision_id }}</code>
      </details>
      <p v-if="raw && !formal && !loading && !error" class="muted">此模型尚无正式复核版本。</p>
      <p v-if="mode === 'formal' && formal" class="muted">
        {{
          formal.revision.review_status === 'unreviewed'
            ? '未经复核'
            : formal.revision.review_status === 'confirmed'
              ? '已确认'
              : '包含人工修改'
        }}
        · {{ formal.revision.all_confirmed ? '全部确认' : '尚未全部确认' }}
      </p>
      <p v-if="!loading && !error && !rows.length" class="muted">
        {{ raw ? '当前结果没有检测框。' : '选择已有模型结果后查看。' }}
      </p>
      <div v-if="rows.length" class="result-table">
        <table>
          <thead>
            <tr>
              <th>类别 / 状态</th>
              <th>原始分数</th>
              <th>规范坐标</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.id">
              <td>
                {{ row.category }}<br /><span class="muted"
                  >{{ row.source === 'manual' ? '人工新增' : '模型来源' }} ·
                  {{ row.included ? '保留' : '已排除' }}{{ row.confirmed ? ' · 已确认' : '' }}</span
                >
              </td>
              <td>
                {{
                  row.confidence === null ? '无模型分数' : `${(row.confidence * 100).toFixed(1)}%`
                }}
              </td>
              <td>
                {{
                  [row.rectangle.x1, row.rectangle.y1, row.rectangle.x2, row.rectangle.y2]
                    .map((value) => value.toFixed(1))
                    .join(', ')
                }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="muted">
        两个模型的检测框分别显示。原始分数只对应模型预测，不能用于判断修改后的类别或位置。正式结果不包含草稿。
      </p>
      <p class="muted">要修改当前模型的结果，请点击“复核此模型”。</p>
    </div>
  </section>
</template>

<style scoped>
.result-panel .panel-heading {
  flex-wrap: wrap;
  padding: var(--space-3) var(--space-4);
}

.result-content {
  grid-template-columns: minmax(0, 1fr);
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4);
}

.result-identity,
.revision-details {
  overflow-wrap: anywhere;
}

.revision-details summary {
  color: var(--accent);
  cursor: pointer;
  min-height: 44px;
  padding-block: var(--space-2);
}

.panel-heading button[aria-disabled='true'] {
  cursor: wait;
  opacity: 0.6;
}

.result-table {
  overflow: auto;
  max-height: 420px;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
}

th {
  position: sticky;
  top: 0;
  background: var(--surface-muted);
  white-space: nowrap;
}

td {
  font-variant-numeric: tabular-nums;
  vertical-align: top;
  overflow-wrap: anywhere;
}

th,
td {
  padding: var(--space-2);
  text-align: left;
  border-bottom: 1px solid var(--border);
}

.button[aria-pressed='true'] {
  background: var(--accent-soft);
  color: var(--accent);
}
</style>
