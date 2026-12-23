<script setup lang="ts">
import { CircleAlert, RefreshCw, RotateCcw } from '@lucide/vue'
import { computed, nextTick, onScopeDispose, ref, shallowRef, useTemplateRef, watch } from 'vue'
import {
  DetectionSourceError,
  type DetectionApi,
  type ModelCatalog,
  type RedetectionRequest,
  type TaskDetail,
} from './detectionApi'
import DetectionAdmissionFeedback from './DetectionAdmissionFeedback.vue'
import DetectionConfiguration from './DetectionConfiguration.vue'
import { taskDetectionOptions, validDetectionOptions } from './detectionOptions'
import { createRequestScope } from '@/shared/api/requestScope'
import {
  rejectedDetectionAdmission,
  rejectedDetectionConfiguration,
  useWriteCommand,
} from './useWriteCommand'
import { asApiFailure, readFailureMessage } from '@/shared/api/errors'
const props = defineProps<{
  api: Pick<DetectionApi, 'models' | 'redetect'>
  task: TaskDetail
  ordinal: number
  writable: boolean
  disabled?: boolean
  active: boolean
  generation: number
  compareEnabled?: boolean
}>()
const emit = defineEmits<{
  lock: [value: boolean]
  uncertain: [value: boolean]
  accepted: [task: string]
}>()
const opened = ref(false),
  loading = ref(false),
  error = ref(''),
  confirmed = ref(false),
  mustRead = ref(false)
const options = ref(taskDetectionOptions(props.task))
const readRetry = useTemplateRef<HTMLButtonElement>('readRetry')
const configurationLegend = useTemplateRef<HTMLElement>('configurationLegend')
const confirmation = useTemplateRef<HTMLInputElement>('confirmation')
const sourceFeedback = useTemplateRef<HTMLElement>('sourceFeedback')
// Only an explicit selection pins a list. Otherwise follow the image in the viewer.
const chosenImages = ref<number[] | null>(null)
const images = computed({
  get: () => chosenImages.value ?? [props.ordinal],
  set: (value: number[]) => {
    chosenImages.value = value
  },
})
const catalog = shallowRef<ModelCatalog | null>(null),
  scope = createRequestScope()
const source = props.task.task_id
const command = useWriteCommand(
  (body: RedetectionRequest, key, signal) => props.api.redetect(source, body, key, signal),
  rejectedDetectionAdmission,
)
const locked = computed(() => command.locked.value || loading.value)
const available = computed(() => props.task.items)
const unfinishedLabels = {
  failed: '检测失败',
  interrupted: '已中断',
  cancelled: '已取消',
}
function unfinishedLabel(item: TaskDetail['items'][number]) {
  if (item.result_refs?.models?.length) return ''
  const status = item.status
  return status === 'failed' || status === 'interrupted' || status === 'cancelled'
    ? unfinishedLabels[status]
    : ''
}
const unfinished = computed(() =>
  available.value.filter(unfinishedLabel).map((item) => item.ordinal),
)
const selectionSummary = computed(() => {
  const ids = images.value
  if (!ids.length) return '请选择要重检的影像。'
  const range =
    ids.length <= 5 ? '第 ' + ids.map((id) => id + 1).join('、') + ' 张' : ids.length + ' 张影像'
  return `本次重检${range}。`
})
const sourceOrder = computed(() => [...images.value].sort((first, second) => first - second))
const orderChanged = computed(() =>
  images.value.some((id, index) => id !== sourceOrder.value[index]),
)
const unavailable = computed(() => {
  const error = command.error.value
  return error instanceof DetectionSourceError ? error.ordinals : []
})
const affected = computed(() => unavailable.value.filter((id) => images.value.includes(id)))
const allAffected = computed(
  () => affected.value.length > 0 && affected.value.length === images.value.length,
)
const sourceError = computed(() => {
  const failure = command.error.value
  if (failure?.kind !== 'http') return ''
  if (unavailable.value.length) {
    const ids = affected.value
    if (!ids.length) return ''
    const range =
      ids.length <= 5 ? '第 ' + ids.map((id) => id + 1).join('、') + ' 张' : ids.length + ' 张'
    return `${range}原图未能读取，未创建新任务。`
  }
  if (failure.status === 404 && failure.code === 'resource_not_found')
    return '上次提交的来源任务或原图未找到。请核对选片，可移除缺失的影像后重试，或重新上传。'
  if (failure.status === 413 && failure.code === 'upload_too_large')
    return '上次选择的来源影像超过大小上限，请减少选片后重新确认。'
  return ''
})
async function removeUnavailable() {
  if (locked.value || props.disabled || !props.writable || mustRead.value || !affected.value.length)
    return
  images.value = images.value.filter((id) => !unavailable.value.includes(id))
  await nextTick()
  const target = images.value.length ? confirmation.value : configurationLegend.value
  target?.focus()
}
function selectAllImages() {
  const remaining = available.value
    .map((item) => item.ordinal)
    .filter((id) => !images.value.includes(id))
  images.value = [...images.value, ...remaining]
}
const sourceActive = computed(() => ['queued', 'running'].includes(props.task.status))
const canSubmit = computed(
  () =>
    props.writable &&
    !props.disabled &&
    !props.active &&
    !sourceActive.value &&
    !locked.value &&
    !mustRead.value &&
    confirmed.value &&
    images.value.length > 0 &&
    images.value.length <= 50 &&
    (props.compareEnabled !== false || options.value.model_ids.length <= 1) &&
    images.value.every((id) => available.value.some((item) => item.ordinal === id)) &&
    validDetectionOptions(options.value, catalog.value),
)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
watch(
  () => command.uncertain.value && !command.busy.value,
  (value) => emit('uncertain', value),
  { flush: 'sync' },
)
watch(
  [images, options, () => props.ordinal],
  () => {
    confirmed.value = false
  },
  { deep: true, flush: 'sync' },
)
watch(
  () => props.generation,
  () => {
    scope.dispose()
    loading.value = false
    mustRead.value = true
    confirmed.value = false
    error.value = ''
  },
  { flush: 'sync' },
)
onScopeDispose(() => {
  scope.dispose()
  emit('uncertain', false)
  emit('lock', false)
})
async function load(event: MouseEvent) {
  if (locked.value || props.disabled) return
  const trigger = event.currentTarget
  opened.value = true
  confirmed.value = false
  mustRead.value = true
  error.value = ''
  loading.value = true
  const ticket = scope.begin()
  try {
    catalog.value = ticket.accept(await props.api.models(ticket.signal))
    mustRead.value = false
  } catch (cause) {
    if (ticket.isCurrent()) error.value = readFailureMessage(asApiFailure(cause))
  } finally {
    if (ticket.isCurrent()) {
      loading.value = false
      await nextTick()
      if (
        event.detail === 0 &&
        ticket.isCurrent() &&
        (document.activeElement === document.body || document.activeElement === trigger)
      ) {
        const target = error.value ? readRetry.value : configurationLegend.value
        target?.focus()
      }
    }
  }
}
async function submit(replay = false) {
  if (!props.writable || props.disabled || command.busy.value) return
  if (replay ? !command.uncertain.value : !canSubmit.value) return
  const result = replay
    ? await command.retry()
    : await command.execute({
        ...options.value,
        model_ids: [...options.value.model_ids],
        item_ordinals: [...images.value],
      })
  if (result) emit('accepted', result.task_id)
  else if (!command.uncertain.value) {
    confirmed.value = false
    const failure = command.error.value
    if (sourceError.value) {
      await nextTick()
      if (document.activeElement === document.body) sourceFeedback.value?.focus()
    } else if (!(
      failure &&
      rejectedDetectionConfiguration(failure) &&
      failure.code === 'cuda_unavailable'
    ))
      mustRead.value = true
  }
}
</script>
<template>
  <section class="redetect-panel" aria-label="从已保存影像重新检测">
    <p v-if="!available.length">此任务没有可复用的来源项，请重新上传影像创建新任务。</p>
    <p v-if="sourceActive">来源任务尚未结束，请等待结束后重新检测。</p>
    <p v-if="!writable">当前只读，获得编辑权限后可以创建重新检测任务。</p>
    <button
      v-if="!opened"
      class="button"
      type="button"
      :disabled="!writable || disabled || sourceActive || !available.length"
      @click="load"
    >
      <RotateCcw :size="16" aria-hidden="true" />
      使用原始影像重新检测
    </button>
    <template v-else>
      <h3>创建新的检测任务</h3>
      <details class="source-details">
        <summary>查看来源编号</summary>
        <p>来源任务 {{ task.task_id }}</p>
        <p>患者 {{ task.patient_id }}</p>
      </details>
      <p v-if="!task.parameters">旧任务参数不完整，以下是本次新配置，请核对后提交。</p>
      <p class="muted">每次最多 50 张原图，合计 250 MiB。原图缺失或暂存上传过期时，请重新上传。</p>
      <p v-if="loading" role="status">正在核对当前模型…</p>
      <div v-if="error" class="button-row">
        <p role="alert">读取当前模型失败。{{ error }}</p>
        <button
          ref="readRetry"
          class="button"
          type="button"
          :disabled="locked || disabled"
          @click="load"
        >
          <RefreshCw :size="16" aria-hidden="true" />重试读取当前模型
        </button>
      </div>
      <fieldset :disabled="locked || disabled || !writable || mustRead">
        <legend ref="configurationLegend" tabindex="-1">选择来源影像与本次配置</legend>
        <div class="button-row">
          <span role="status">已选 {{ images.length }} / {{ available.length }} 张</span>
          <template v-if="available.length > 1">
            <button
              class="button"
              type="button"
              :disabled="images.length === available.length || available.length > 50"
              @click="selectAllImages"
            >
              全选来源影像
            </button>
            <button
              class="button"
              type="button"
              :disabled="chosenImages === null"
              @click="chosenImages = null"
            >
              仅选当前影像
            </button>
            <button
              v-if="unfinished.length && unfinished.length < available.length"
              class="button"
              type="button"
              @click="images = [...unfinished]"
            >
              仅选未完成检测的 {{ unfinished.length }} 张
            </button>
          </template>
        </div>
        <div class="source-images">
          <label
            v-for="item in available"
            :key="item.ordinal"
            :class="{ unavailable: unavailable.includes(item.ordinal) }"
          >
            <input v-model="images" type="checkbox" :value="item.ordinal" />
            <span>
              影像 {{ item.ordinal + 1 }}{{ item.ordinal === ordinal ? '（当前）' : '' }}
              <small v-if="unavailable.includes(item.ordinal)">
                <CircleAlert :size="15" aria-hidden="true" />上次读取失败
              </small>
              <small v-else class="muted">
                <template v-if="unfinishedLabel(item)">{{ unfinishedLabel(item) }} · </template>
                {{
                  item.image_id
                    ? '已保存原图'
                    : task.redetection_source
                      ? '沿用上次输入'
                      : '暂存上传'
                }}
              </small>
            </span>
          </label>
        </div>
        <details v-if="images.length > 1" class="source-details">
          <summary>核对重检顺序</summary>
          <ol class="selection-order" aria-label="本次重检顺序">
            <li v-for="(id, index) in images" :key="id">
              新任务影像 {{ index + 1 }} · 来源影像 {{ id + 1 }}
            </li>
          </ol>
          <button
            class="button"
            type="button"
            :disabled="!orderChanged"
            @click="images = [...sourceOrder]"
          >
            按来源影像序号排序
          </button>
        </details>
        <p v-if="compareEnabled === false && options.model_ids.length > 1">
          来源包含双模型，但当前对比已关闭。请只保留一个模型后提交；来源结果保持不变。
        </p>
        <DetectionConfiguration
          v-model:options="options"
          :catalog="catalog"
          :compare-enabled="compareEnabled"
        />
        <p role="status" class="selection-summary">
          {{ selectionSummary }}
          <strong v-if="images.length && !images.includes(ordinal)">
            当前影像 {{ ordinal + 1 }} 不在本次重检范围内。
          </strong>
        </p>
        <label class="confirm-rerun">
          <input
            ref="confirmation"
            v-model="confirmed"
            type="checkbox"
            :disabled="!images.length"
          />
          我确认新建任务，保留来源任务和原复核
        </label>
      </fieldset>
      <button class="button" type="button" :disabled="!canSubmit" @click="submit()">
        <RotateCcw :size="16" aria-hidden="true" />
        创建重新检测任务
      </button>
      <p v-if="active">已有检测任务执行中，请等待结束；未知请求仍可按原标识重试。</p>
      <div v-if="sourceError" class="button-row source-feedback">
        <p id="source-failure" ref="sourceFeedback" tabindex="-1" role="alert">
          {{ sourceError }}
          <template v-if="allAffected">请检查原图，或核对患者后重新上传。</template>
          <template v-else-if="affected.length">可先重检其余影像，也可恢复原图后重试。</template>
        </p>
        <a v-if="allAffected" class="button" href="#detection-setup">前往新建检测</a>
        <button
          v-else-if="affected.length"
          type="button"
          class="button"
          aria-describedby="source-failure"
          :disabled="locked || disabled || !writable || mustRead"
          @click="removeUnavailable"
        >
          取消勾选这 {{ affected.length }} 张
        </button>
      </div>
      <DetectionAdmissionFeedback
        v-else-if="command.error.value && !unavailable.length"
        v-model:device="options.device"
        :error="command.error.value"
        :disabled="!writable || !!disabled || locked || mustRead"
        :needs-model-check="mustRead"
      />
      <template v-if="command.uncertain.value"
        ><p role="alert">受理结果尚未确认。可先刷新上方任务列表，再用原影像和参数重试。</p>
        <button
          class="button"
          type="button"
          :disabled="!writable || disabled || command.busy.value"
          @click="submit(true)"
        >
          重试原重新检测请求
        </button></template
      >
      <button
        v-else-if="mustRead && !loading && !error"
        class="button"
        type="button"
        :disabled="locked || disabled"
        @click="load"
      >
        <RefreshCw :size="16" aria-hidden="true" />
        重新核对本次配置
      </button>
      <button class="button" type="button" :disabled="locked" @click="opened = false">
        收起重新检测配置
      </button>
    </template>
  </section>
</template>

<style scoped>
.redetect-panel {
  display: grid;
  justify-items: start;
  gap: var(--space-2);
  min-width: 0;
  overflow-wrap: anywhere;
}

.redetect-panel fieldset {
  box-sizing: border-box;
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  width: 100%;
  margin: 0;
  padding: var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}

.redetect-panel legend {
  padding-inline: var(--space-1);
  font-weight: 600;
}

.source-details {
  max-width: 100%;
}

.source-details summary {
  display: list-item;
  padding-block: var(--space-1);
  color: var(--accent);
  cursor: pointer;
}

.selection-order {
  display: grid;
  gap: var(--space-1);
  max-height: 12rem;
  overflow: auto;
  padding: var(--space-2) var(--space-3);
  margin: 0;
  list-style: none;
  background: var(--surface-muted);
  border-radius: var(--radius-md);
}

.source-images {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 13rem), 1fr));
  gap: var(--space-2);
}

.confirm-rerun,
.source-images label {
  display: flex;
  align-items: center;
  min-height: 44px;
  gap: var(--space-2);
}

.source-images label {
  padding: var(--space-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}

.source-images small {
  display: block;
  font-size: 14px;
}

.source-feedback {
  justify-self: stretch;
  padding: var(--space-3);
  background: var(--notice-bg);
  color: var(--notice-text);
  border-radius: var(--radius-md);
}

.source-images .unavailable small {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  font-weight: 600;
}

.selection-summary strong {
  color: var(--notice-text);
}

.source-images label:has(:checked) {
  background: var(--accent-soft);
  border-color: var(--accent);
}
</style>
