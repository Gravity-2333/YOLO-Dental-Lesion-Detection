<script setup lang="ts">
import { CircleAlert, ImagePlus, Play, RefreshCw, SlidersHorizontal, Undo2, X } from '@lucide/vue'
import { computed, nextTick, onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import PatientPicker from './PatientPicker.vue'
import DetectionConfiguration from './DetectionConfiguration.vue'
import DetectionAdmissionFeedback from './DetectionAdmissionFeedback.vue'
import PendingUploadPreview from './PendingUploadPreview.vue'
import { defaultDetectionOptions, validDetectionOptions } from './detectionOptions'
import {
  DetectionSourceError,
  type DetectionApi,
  type ModelCatalog,
  type Patient,
} from './detectionApi'
import { usePendingUploads, type UploadMode } from './usePendingUploads'
import {
  rejectedDetectionAdmission,
  rejectedDetectionConfiguration,
  useWriteCommand,
} from './useWriteCommand'
import { asApiFailure, readFailureMessage, type ApiFailure } from '@/shared/api/errors'
import type { components } from '@/shared/api/generated/schema'

const props = defineProps<{
  api: DetectionApi
  writable: boolean
  active: boolean
  disabled: boolean
  loadPreferences?: (signal?: AbortSignal) => Promise<components['schemas']['SettingsDetail']>
}>()
const emit = defineEmits<{
  accepted: [taskId: string]
  lock: [locked: boolean]
  uncertain: [value: boolean]
  preferences: [value: components['schemas']['SettingsDetail']]
}>()
const patient = shallowRef<Patient | null>(null)
const catalog = shallowRef<ModelCatalog | null>(null)
const options = ref(defaultDetectionOptions())
const compareEnabled = ref(true)
const pendingUploads = usePendingUploads(props.api)
const {
  uploads,
  removed,
  messages: uploadMessages,
  busy: uploading,
  error: uploadError,
  retrySelection,
  replacementFailed,
  needsDecision,
  needsReupload,
  reuploadPositions,
} = pendingUploads
const fileInput = ref<HTMLInputElement | null>(null)
const addButton = ref<HTMLButtonElement | null>(null)
const retryButton = ref<HTMLButtonElement | null>(null)
const reuploadButton = ref<HTMLButtonElement | null>(null)
const replaceButton = ref<HTMLButtonElement | null>(null)
const startButton = ref<HTMLButtonElement | null>(null)
const uploadList = ref<HTMLUListElement | null>(null)
const undoButton = ref<HTMLButtonElement | null>(null)
const visibleNoticeLines = 4
let uploadMode: UploadMode = 'append'
let pickerPatient: string | undefined
const catalogLoading = ref(false)
const catalogNeedsCheck = ref(false)
const patientLocked = ref(false)
const error = shallowRef<ApiFailure | null>(null)
const lifetime = new AbortController()
const submit = useWriteCommand(props.api.submit, rejectedDetectionAdmission)
watch(
  () => submit.uncertain.value && !submit.busy.value,
  (value) => emit('uncertain', value),
  { flush: 'sync' },
)
const locked = computed(() => submit.locked.value || uploading.value || catalogLoading.value)
const canSelectFiles = computed(
  () =>
    props.writable && !props.disabled && !patientLocked.value && !locked.value && !!patient.value,
)
const hasUnsubmittedFiles = computed(
  () => uploading.value || uploads.value.length > 0 || !!retrySelection.value,
)
const offerReupload = computed(
  () => needsReupload.value && !needsDecision.value && !uploading.value,
)
const partialReupload = computed(
  () => needsReupload.value && reuploadPositions.value.length < uploads.value.length,
)
const reuploadLabel = computed(() => {
  if (!partialReupload.value) return '重新上传当前选片'
  const positions = reuploadPositions.value
  return positions.length === 1
    ? `重传第 ${positions[0]} 张影像`
    : `只重传这 ${positions.length} 张影像`
})
const reuploadNotice = computed(() => {
  if (!partialReupload.value) return '未创建任务。请核对患者，重新上传标记为“待重传”的影像。'
  const ids = reuploadPositions.value
  const range = ids.length <= 5 ? `第 ${ids.join('、')} 张` : `${ids.length} 张`
  return `未创建任务。${range}暂存影像无法读取。只需重传标记的影像，顺序不变。`
})
const queueStatus = computed(() => {
  const count = uploads.value.length
  if (submit.busy.value) return `提交中 ${count} 张`
  if (submit.uncertain.value) return `待确认 ${count} 张`
  const pending = reuploadPositions.value.length
  if (partialReupload.value) return `已就绪 ${count - pending} 张 · 待重传 ${pending} 张`
  return `${pending ? '待重传' : '已就绪'} ${count} 张`
})
const uploadFailureMessage = computed(() => {
  const cause = uploadError.value
  if (cause?.kind === 'network') return '上传连接中断。'
  if (cause?.kind === 'timeout') return '等待上传结果超时。'
  if (cause?.code === 'context_changed' || cause?.code === 'session_action_pending')
    return '上传期间会话或编辑权限发生变化，本次文件尚未加入列表。'
  if (cause?.code === 'internal_error') return '主机未能返回本次上传的完整结果。'
  return cause?.message ?? ''
})
function confirmPatientChange(nextName: string) {
  if (!hasUnsubmittedFiles.value) return true
  const action = nextName ? `切换到「${nextName}」` : '取消选择患者'
  return window.confirm(`${action}将清空当前患者的待检选片。继续吗？`)
}
onBeforeRouteLeave(() => {
  if (submit.locked.value) return false
  return (
    !hasUnsubmittedFiles.value || window.confirm('离开工作台将清空本次尚未提交的选片。确定离开吗？')
  )
})
watch(
  hasUnsubmittedFiles,
  (pending, _, onCleanup) => {
    if (!pending) return
    function warnUnload(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warnUnload)
    onCleanup(() => window.removeEventListener('beforeunload', warnUnload))
  },
  { flush: 'sync' },
)
let initialized = false
watch(
  () => locked.value || patientLocked.value,
  (value) => emit('lock', value),
  { flush: 'sync' },
)
const canSubmit = computed(
  () =>
    props.writable &&
    !props.disabled &&
    !props.active &&
    !needsDecision.value &&
    !needsReupload.value &&
    !catalogNeedsCheck.value &&
    !locked.value &&
    !patientLocked.value &&
    patient.value !== null &&
    uploads.value.length > 0 &&
    (compareEnabled.value || options.value.model_ids.length <= 1) &&
    validDetectionOptions(options.value, catalog.value),
)
async function loadModels(applySaved = false) {
  if (locked.value || props.disabled) return
  catalogLoading.value = true
  error.value = null
  try {
    const [result, preferences] = await Promise.all([
      props.api.models(lifetime.signal),
      (!initialized || applySaved) && props.loadPreferences
        ? props.loadPreferences(lifetime.signal)
        : Promise.resolve(null),
    ])
    if (lifetime.signal.aborted) return
    catalog.value = result
    catalogNeedsCheck.value = false
    const preferred = result.items.find(
      (model) => model.model_id === result.default_model_id && model.available,
    )
    if (preferences) {
      if (
        applySaved &&
        !preferences.viewing.enable_compare &&
        options.value.model_ids.length > 1 &&
        !window.confirm(
          `已保存偏好关闭了对比，应用后将使用主模型 ${preferences.detection.model_ids[0]}，替换本次双模型选择。历史结果不变。`,
        )
      )
        return
      options.value = { ...preferences.detection, model_ids: [...preferences.detection.model_ids] }
      compareEnabled.value = preferences.viewing.enable_compare
      emit('preferences', preferences)
    } else if (!initialized) options.value.model_ids = preferred ? [preferred.model_id] : []
    initialized = true
    // No silent substitute if the configured default model is unavailable.
  } catch (failure) {
    if (!lifetime.signal.aborted) error.value = asApiFailure(failure)
  } finally {
    if (!lifetime.signal.aborted) catalogLoading.value = false
  }
}
function selectPatient(value: Patient | null) {
  if (patient.value?.patient_id !== value?.patient_id) pendingUploads.reset()
  patient.value = value
}
function pickFiles(mode: UploadMode) {
  if (!canSelectFiles.value || !pendingUploads.canChoose(mode)) return
  uploadMode = mode
  pickerPatient = patient.value?.patient_id
  fileInput.value?.click()
}
async function selectFiles(event: Event) {
  const input = event.target
  if (!(input instanceof HTMLInputElement)) return
  const files = Array.from(input.files ?? [])
  input.value = ''
  const intendedPatient = pickerPatient
  pickerPatient = undefined
  if (!canSelectFiles.value || (intendedPatient && intendedPatient !== patient.value?.patient_id))
    return
  await revealUpload(await pendingUploads.select(files, uploadMode))
}
async function revealUpload(id: string | undefined, focus = false) {
  if (!id) return
  await nextTick()
  const list = uploadList.value
  const index = uploads.value.findIndex((upload) => upload.upload_id === id)
  if (index < 0) return
  const row = list?.children.item(index)
  if (!list || !row) return
  // Only move the inner queue when a background upload finishes.
  list.scrollTop +=
    row.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientTop
  if (focus) row.querySelector<HTMLButtonElement>('.preview-file')?.focus()
}
async function undoRemove() {
  if (canSelectFiles.value) await revealUpload(pendingUploads.undoRemove(), true)
}
async function removeUpload(id: string, index: number) {
  if (!canSelectFiles.value || needsDecision.value) return
  pendingUploads.remove(id)
  await nextTick()
  const buttons = uploadList.value?.querySelectorAll<HTMLButtonElement>('.remove-upload')
  const target =
    buttons?.[Math.min(index, buttons.length - 1)] ?? undoButton.value ?? addButton.value
  target?.focus()
}
async function retryFiles() {
  if (!canSelectFiles.value) return
  const restoring = needsReupload.value
  const id = retrySelection.value ? await pendingUploads.retry() : await pendingUploads.reupload()
  await revealUpload(id)
  await nextTick()
  if (document.activeElement === document.body) {
    const target =
      retryButton.value ??
      replaceButton.value ??
      (restoring && canSubmit.value ? startButton.value : addButton.value)
    target?.focus({ preventScroll: !restoring })
  }
}
async function useReadyList() {
  pendingUploads.clearFeedback()
  await nextTick()
  const target = canSubmit.value ? startButton.value : (reuploadButton.value ?? addButton.value)
  target?.focus()
}
async function start(retry = false) {
  if (!props.writable || props.disabled || (!retry && !canSubmit.value)) return
  const result = retry
    ? await submit.retry()
    : patient.value
      ? await submit.execute({
          patient_id: patient.value.patient_id,
          upload_ids: uploads.value.map((upload) => upload.upload_id),
          ...options.value,
          model_ids: [...options.value.model_ids],
        })
      : null
  if (result) {
    pendingUploads.reset()
    emit('accepted', result.task_id)
  } else if (
    submit.error.value instanceof DetectionSourceError ||
    (submit.error.value?.kind === 'http' &&
      submit.error.value.status === 404 &&
      submit.error.value.code === 'resource_not_found')
  ) {
    const failure = submit.error.value
    const ordinals = failure instanceof DetectionSourceError ? failure.ordinals : undefined
    pendingUploads.markUnavailable(ordinals)
    submit.error.value = null
    await revealUpload(uploads.value[ordinals?.[0] ?? 0]?.upload_id)
    if (document.activeElement === document.body || document.activeElement === startButton.value)
      reuploadButton.value?.focus()
  } else if (
    submit.error.value?.code === 'model_unavailable' &&
    rejectedDetectionConfiguration(submit.error.value)
  ) {
    catalogNeedsCheck.value = true
  }
}
onMounted(() => {
  void loadModels()
})
onScopeDispose(() => {
  lifetime.abort()
  emit('uncertain', false)
  emit('lock', false)
})
</script>

<template>
  <section id="detection-setup" tabindex="-1" class="setup-panel" aria-label="本次检测配置">
    <PatientPicker
      :api="api"
      :writable="writable"
      :disabled="locked || disabled"
      :confirm-change="confirmPatientChange"
      @select="selectPatient"
      @lock="patientLocked = $event"
    />
    <fieldset :disabled="locked || patientLocked || disabled" class="configuration">
      <legend>模型与参数</legend>
      <DetectionConfiguration
        v-model:options="options"
        :catalog="catalog"
        :compare-enabled="compareEnabled"
      >
        <template #actions>
          <p v-if="catalogLoading" role="status">正在核对模型…</p>
          <button
            class="button model-action"
            type="button"
            :disabled="catalogLoading"
            @click="loadModels()"
          >
            <RefreshCw :size="16" aria-hidden="true" />
            刷新模型
          </button>
          <button
            v-if="loadPreferences"
            class="button model-action"
            type="button"
            :disabled="catalogLoading"
            @click="loadModels(true)"
          >
            <SlidersHorizontal :size="16" aria-hidden="true" />
            用偏好替换本次配置
          </button>
        </template>
      </DetectionConfiguration>
      <h2 class="upload-heading">待检测影像</h2>
      <div class="upload-toolbar">
        <input
          ref="fileInput"
          hidden
          aria-label="待检测影像"
          type="file"
          accept="image/png,image/jpeg,.png,.jpg,.jpeg"
          multiple
          :disabled="!canSelectFiles || !!retrySelection"
          @change="selectFiles"
        />
        <button
          ref="addButton"
          class="button"
          type="button"
          :disabled="!canSelectFiles || !pendingUploads.canChoose('append')"
          @click="pickFiles('append')"
        >
          <ImagePlus :size="16" aria-hidden="true" />添加影像
        </button>
        <button
          v-if="uploads.length"
          class="button"
          type="button"
          :disabled="!canSelectFiles || !pendingUploads.canChoose('replace')"
          @click="pickFiles('replace')"
        >
          替换整批
        </button>
        <span v-if="uploads.length" role="status">{{ queueStatus }}</span>
      </div>
      <p class="muted">
        支持 PNG 和 JPEG。每批最多 50 张，每张不超过 20 MiB，总计不超过 250 MiB。
        {{ !patient ? '请先选择患者。' : '' }}
      </p>
      <p v-if="uploading" role="status">正在上传并校验影像…</p>
      <div
        v-if="uploadMessages.length || uploadError"
        id="upload-choices"
        class="upload-notice"
        role="alert"
        tabindex="-1"
      >
        <CircleAlert :size="17" aria-hidden="true" />
        <div>
          <div v-if="uploadMessages.length">
            <p v-for="(message, index) in uploadMessages.slice(0, visibleNoticeLines)" :key="index">
              {{ message }}
            </p>
            <details v-if="uploadMessages.length > visibleNoticeLines" class="upload-more">
              <summary>其余 {{ uploadMessages.length - visibleNoticeLines }} 条提示</summary>
              <p v-for="(message, index) in uploadMessages.slice(visibleNoticeLines)" :key="index">
                {{ message }}
              </p>
            </details>
          </div>
          <p v-if="uploadError">{{ uploadFailureMessage }}</p>
          <template v-if="retrySelection">
            <details class="retry-files">
              <summary>
                待重传 {{ retrySelection.candidates.length }} 张（{{
                  { replace: '替换整批', append: '追加到列表', reupload: '当前选片' }[
                    retrySelection.mode
                  ]
                }}）
              </summary>
              <ul>
                <li v-for="candidate in retrySelection.candidates" :key="candidate.position">
                  本次第 {{ candidate.position }} 个文件 · {{ candidate.file.name }}
                </li>
              </ul>
            </details>
            <div class="button-row">
              <button
                ref="retryButton"
                class="button"
                type="button"
                :disabled="!canSelectFiles"
                @click="retryFiles"
              >
                <RefreshCw :size="16" aria-hidden="true" />重试本次上传
              </button>
              <button class="button" type="button" @click="useReadyList">放弃本次重试</button>
            </div>
          </template>
          <div v-else-if="replacementFailed" class="button-row">
            <button
              ref="replaceButton"
              class="button"
              type="button"
              :disabled="!canSelectFiles"
              @click="pickFiles('replace')"
            >
              重新选择替换文件
            </button>
            <button class="button" type="button" @click="useReadyList">
              {{ needsReupload ? '返回选片' : `沿用当前 ${uploads.length} 张影像` }}
            </button>
          </div>
        </div>
      </div>
      <ul v-if="uploads.length" ref="uploadList" class="uploaded-list" aria-label="待检测影像列表">
        <li v-for="(upload, index) in uploads" :key="upload.upload_id">
          <PendingUploadPreview
            :upload="upload"
            :position="index + 1"
            :needs-reupload="reuploadPositions.includes(index + 1)"
          />
          <button
            class="button remove-upload"
            type="button"
            :disabled="!canSelectFiles || needsDecision"
            :aria-label="`移除第 ${index + 1} 张 ${upload.original_name}`"
            @click="removeUpload(upload.upload_id, index)"
          >
            <X :size="16" aria-hidden="true" />移除
          </button>
        </li>
      </ul>
      <div v-if="removed" class="removed-upload">
        <p class="muted" role="status">
          已移除第 {{ removed.index + 1 }} 张 · {{ removed.upload.original_name }}
        </p>
        <button
          ref="undoButton"
          class="button"
          type="button"
          :disabled="!canSelectFiles || needsDecision"
          @click="undoRemove"
        >
          <Undo2 :size="16" aria-hidden="true" />撤销移除
        </button>
      </div>
    </fieldset>
    <p v-if="!writable" class="muted">
      当前只读。请先<a href="#session-permissions">确认连接和编辑权限</a>。
    </p>
    <p v-if="active" class="muted">已有任务正在执行，结束后可提交下一批。</p>
    <p v-if="patient && uploads.length" class="submission-summary">
      <template v-if="submit.locked.value">
        <strong>{{ patient.display_name }}</strong> · 本次请求包含 {{ uploads.length }} 张影像。
      </template>
      <template v-else-if="needsReupload">
        <strong>{{ patient.display_name }}</strong> · 已保留 {{ uploads.length }} 张选片。
        <a v-if="needsDecision" href="#upload-choices">先处理上传失败的文件</a>
      </template>
      <template v-else-if="needsDecision">
        <strong>{{ patient.display_name }}</strong> 当前有 {{ uploads.length }} 张就绪影像。
        <a href="#upload-choices">{{
          retrySelection ? '先处理待重传文件' : '先确认替换失败后的选片'
        }}</a>
      </template>
      <template v-else>
        将为 <strong>{{ patient.display_name }}</strong> 检测
        <strong>{{ uploads.length }} 张就绪影像</strong>。
      </template>
      <small>档案 ID {{ patient.patient_id }}</small>
    </p>
    <p v-if="!catalogLoading && !validDetectionOptions(options, catalog)" class="muted">
      请选择可用模型，并将检测参数中的两个阈值设在 0.01 至 0.99 之间。
    </p>
    <p v-if="error" role="alert">{{ readFailureMessage(error) }}</p>
    <div v-if="offerReupload" id="reupload-notice" class="upload-notice" role="alert">
      <CircleAlert :size="17" aria-hidden="true" />
      <p>{{ reuploadNotice }}</p>
    </div>
    <DetectionAdmissionFeedback
      v-if="submit.error.value && !(writable && submit.error.value.code === 'lease_conflict')"
      v-model:device="options.device"
      :error="submit.error.value"
      :disabled="!writable || disabled || locked || patientLocked"
      :needs-model-check="catalogNeedsCheck"
    >
      <template #model-action>
        <button
          class="button"
          type="button"
          :disabled="locked || disabled || patientLocked"
          @click="loadModels()"
        >
          <RefreshCw :size="16" aria-hidden="true" />重新核对所选模型
        </button>
      </template>
    </DetectionAdmissionFeedback>
    <div class="button-row">
      <button
        v-if="offerReupload"
        ref="reuploadButton"
        aria-describedby="reupload-notice"
        class="button button-primary"
        type="button"
        :disabled="!canSelectFiles"
        @click="retryFiles"
      >
        <RefreshCw :size="16" aria-hidden="true" />{{ reuploadLabel }}
      </button>
      <button
        ref="startButton"
        class="button"
        :class="{ 'button-primary': !needsReupload && !submit.uncertain.value }"
        type="button"
        :disabled="!canSubmit"
        @click="start()"
      >
        <Play :size="16" aria-hidden="true" />
        {{ submit.busy.value ? '正在受理…' : '开始检测' }}
      </button>
      <button
        v-if="submit.uncertain.value"
        class="button button-primary"
        type="button"
        :disabled="!writable || disabled || submit.busy.value"
        @click="start(true)"
      >
        重试原检测请求
      </button>
    </div>
    <p v-if="submit.uncertain.value" class="muted" role="status">
      暂时无法确认任务是否已创建。可先刷新最近任务列表。重试会沿用原选片和参数，已受理的任务会直接打开。
    </p>
  </section>
</template>

<style scoped>
.setup-panel {
  container-type: inline-size;
  background: var(--surface);
  border-block: 1px solid var(--border);
  padding: var(--space-5);
  min-width: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
}

.configuration {
  border: 0;
  padding: 0;
  display: grid;
  gap: var(--space-2);
  min-width: 0;
}

.upload-heading {
  font-size: 16px;
  padding-top: var(--space-4);
  border-top: 1px solid var(--border);
}

.configuration legend {
  width: 100%;
  margin-bottom: var(--space-2);
  padding: var(--space-4) 0 0;
  border-top: 1px solid var(--border);
  font-weight: 600;
}

.upload-toolbar,
.uploaded-list li {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.model-action {
  padding-inline: var(--space-2);
}

.upload-toolbar {
  flex-wrap: wrap;
}

.upload-notice {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: start;
  gap: var(--space-2);
  padding: var(--space-3);
  background: var(--notice-bg);
  color: var(--notice-text);
  border-radius: var(--radius-md);
  overflow-wrap: anywhere;
}

.upload-notice svg {
  margin-top: var(--space-1);
}

.retry-files ul {
  max-height: 10rem;
  overflow-y: auto;
  padding-inline-start: var(--space-5);
}

.retry-files {
  margin-block: var(--space-2);
}

.retry-files summary,
.upload-more summary {
  cursor: pointer;
  padding-block: var(--space-2);
}

.submission-summary {
  overflow-wrap: anywhere;
}

.submission-summary a {
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 0.15em;
}

.submission-summary small {
  display: block;
  margin-top: var(--space-1);
  color: var(--text-secondary);
}

.uploaded-list {
  max-height: 14rem;
  overflow: auto;
  font-size: 14px;
  list-style: none;
  margin: 0;
  padding: 0;
}

.uploaded-list li {
  justify-content: space-between;
  padding: var(--space-1) 0;
  border-bottom: 1px solid var(--border);
}

.remove-upload {
  flex: none;
}

.removed-upload {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding-block: var(--space-1);
  overflow-wrap: anywhere;
}

.removed-upload p {
  flex: 1 1 10rem;
}

@media (width <= 420px) {
  .remove-upload {
    min-width: 44px;
    padding-inline: var(--space-2);
  }

  .remove-upload svg {
    display: none;
  }
}
</style>
