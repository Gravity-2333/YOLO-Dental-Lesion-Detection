<script setup lang="ts">
import { ArrowLeft, RefreshCw, ScanLine } from '@lucide/vue'
import { computed, nextTick, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import type { ApiClient } from '@/shared/api/client'
import { ApiFailure, asApiFailure, readFailureMessage } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
import { readWorkbenchPosition } from '@/shared/workbenchPosition'
import { createCasesApi, readCaseLocation, type CaseLocation } from '@/features/cases/casesApi'
import CaseAccessNotice from '@/features/cases/CaseAccessNotice.vue'
import { createReviewContextApi, type ReviewSelection } from './reviewContextApi'
import { createReviewLifecycleApi, type RecoverySource } from './reviewLifecycleApi'
import { useReviewLoader } from './useReviewLoader'
import { optionalVersion } from './reviewCommitChecks'
import { contentKey, documentFromSeed } from './reviewDocument'
import type { ReviewEditor } from './reviewCommands'
import type { SyncAccess } from './draftSynchronizer'
import ReviewEditorPanel from './ReviewEditorPanel.vue'

const props = defineProps<{ client: Pick<ApiClient, 'request'>; access: SyncAccess }>()
const route = useRoute()
const router = useRouter()
const parsed = computed(() => {
  const keys = ['patient', 'task', 'image', 'model', 'raw']
  if (route.query.case !== undefined) keys.push('case')
  if (keys.every((key) => route.query[key] === undefined))
    return { selection: null, invalid: false }
  if (
    keys.some(
      (key) =>
        typeof route.query[key] !== 'string' ||
        !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(String(route.query[key])),
    )
  )
    return { selection: null, invalid: true }
  return {
    selection: {
      ...(typeof route.query.case === 'string' ? { caseId: route.query.case } : {}),
      patientId: String(route.query.patient),
      taskId: String(route.query.task),
      imageId: String(route.query.image),
      modelId: String(route.query.model),
      rawVersion: String(route.query.raw),
    } satisfies ReviewSelection,
    invalid: false,
  }
})
const selection = computed(() => parsed.value.selection)
const returnPosition = computed(() => {
  const current = selection.value
  const origin = readWorkbenchPosition(router.options.history.state)
  if (!current || origin?.task !== current.taskId) return null
  return origin.returnToBatch ? origin : { ...origin, model: current.modelId }
})
function returnToWorkbench() {
  if (!returnPosition.value) return
  const back = router.options.history.state.back
  if (typeof back === 'string' && router.resolve(back).path === '/workbench') router.back()
  else
    void router.push({
      path: '/workbench',
      state: {
        workbenchPosition: returnPosition.value,
        focusWorkbenchResult: !returnPosition.value.returnToBatch,
      },
    })
}
// Authority changes freeze the current editor; only an explicit read-back reloads it.
const contextApi = createReviewContextApi(props.client)
const cases = createCasesApi(props.client)
const loader = useReviewLoader(contextApi, selection, ref(0))
type Loaded = NonNullable<typeof loader.context.value>
type Panel = InstanceType<typeof ReviewEditorPanel>
const view = shallowRef<{
  context: Loaded
  caseLocation: CaseLocation
  source: RecoverySource | null
  supported: boolean
  lifecycle: ReturnType<typeof createReviewLifecycleApi>
  editor: ReviewEditor | null
  position: ReturnType<Panel['readingPosition']> | null
} | null>(null)
const panel = shallowRef<Panel | null>(null)
const reviewAccess = computed(() =>
  view.value?.caseLocation === 'active'
    ? props.access
    : { ...props.access, canWrite: false, epoch: null },
)
const panelVersion = ref(0)
const error = shallowRef<ApiFailure | null>(null),
  metadataLoading = ref(false),
  checking = ref(false)
const metadataScope = createRequestScope(),
  recheckScope = createRequestScope()
const initialError = computed(() => (view.value ? null : (error.value ?? loader.error.value)))
async function readRecovery(context: Loaded, signal: AbortSignal) {
  const lifecycle = createReviewLifecycleApi(props.client, {
    ...context.original,
    predictions: context.original.predictions.map((p) => ({ ...p })),
  })
  let source: RecoverySource | null = null
  let supported = true
  try {
    source = await optionalVersion(lifecycle.recoverySource(signal))
  } catch (cause) {
    if (
      cause instanceof ApiFailure &&
      cause.status === 503 &&
      cause.code === 'capability_unavailable'
    )
      supported = false
    else throw cause
  }
  if (
    source &&
    source.from_older_version !==
      (source.source_base_revision_id !== (context.draft?.base_revision_id ?? null))
  )
    throw new ApiFailure('http', 'revision_conflict', 409)
  const caseLocation = context.caseId
    ? await readCaseLocation(cases, context.caseId, signal)
    : ('active' as const)
  return { lifecycle, source, supported, caseLocation }
}
watch(
  [() => props.access.generation, () => props.access.epoch, () => props.access.canWrite],
  () => {
    recheckScope.dispose()
    checking.value = false
    if (!view.value && selection.value) void loader.reload()
  },
  { flush: 'sync' },
)
watch(
  loader.context,
  async (context) => {
    const ticket = metadataScope.begin()
    recheckScope.dispose()
    checking.value = false
    view.value = null
    error.value = null
    metadataLoading.value = context !== null
    if (!context) return
    try {
      const recovery = ticket.accept(await readRecovery(context, ticket.signal))
      view.value = { context, ...recovery, editor: null, position: null }
    } catch (cause) {
      if (ticket.isCurrent()) error.value = asApiFailure(cause)
    } finally {
      if (ticket.isCurrent()) metadataLoading.value = false
    }
  },
  { flush: 'sync' },
)
async function recheck(replace = false) {
  if (
    checking.value ||
    loader.loading.value ||
    metadataLoading.value ||
    panel.value?.readBlocked(replace)
  )
    return
  const current = view.value
  if (!current) {
    await loader.reload()
    return
  }
  if (
    replace &&
    !window.confirm('重新加载服务端已保存草稿？当前内存中的未同步修改及撤销历史将被替换。')
  )
    return
  const ticket = recheckScope.begin()
  const trigger = document.activeElement
  checking.value = true
  error.value = null
  try {
    const metadata = ticket.accept(await contextApi.load(current.context.selection, ticket.signal))
    // Only reuse decoded pixels for the same immutable original and validated result version.
    if (JSON.stringify(metadata.original) !== JSON.stringify(current.context.original))
      throw new ApiFailure('protocol', 'invalid_review_context')
    const context = Object.freeze({ ...metadata, image: current.context.image })
    const recovery = ticket.accept(await readRecovery(context, ticket.signal))
    const editor = panel.value?.currentEditor() ?? null
    const saved = documentFromSeed(context.original, context.draft ?? context.formal ?? undefined)
    if (!replace && editor && contentKey(editor.snapshot()) !== contentKey(saved))
      throw new ApiFailure('http', 'revision_conflict', 409)
    if (
      !replace &&
      panel.value?.matchesSavedState(context, recovery.source) &&
      current.caseLocation === recovery.caseLocation &&
      current.supported === recovery.supported &&
      JSON.stringify(current.context.models) === JSON.stringify(context.models)
    )
      return
    view.value = {
      context,
      ...recovery,
      editor: replace || recovery.caseLocation !== 'active' ? null : editor,
      position: panel.value?.readingPosition() ?? null,
    }
    panelVersion.value++
  } catch (cause) {
    if (ticket.isCurrent()) error.value = asApiFailure(cause)
  } finally {
    if (ticket.isCurrent()) {
      checking.value = false
      await nextTick()
      if (
        ticket.isCurrent() &&
        trigger instanceof HTMLButtonElement &&
        (document.activeElement === document.body || document.activeElement === trigger)
      ) {
        panel.value?.focusReadResult()
      }
    }
  }
}
onScopeDispose(() => {
  metadataScope.dispose()
  recheckScope.dispose()
})
</script>
<template>
  <div class="page-heading">
    <div>
      <h1>结果复核</h1>
      <p v-if="selection">原始结果只读。草稿提交复核后才会成为正式结果。</p>
    </div>
    <button v-if="returnPosition" type="button" class="button" @click="returnToWorkbench">
      <ArrowLeft :size="16" aria-hidden="true" />
      {{ returnPosition.returnToBatch ? '返回批量导出' : '返回工作台继续阅片' }}
    </button>
  </div>
  <p v-if="parsed.invalid" role="alert">复核地址不完整或无效，请从工作台重新选择检测结果。</p>
  <section v-else-if="!selection" class="review-empty">
    <img src="../../assets/dental-plate.webp" width="840" height="560" alt="" />
    <h2>尚未选择检测结果</h2>
    <p>在工作台选择影像和模型，<span>点击“复核此模型”。</span></p>
    <RouterLink class="button" to="/workbench"
      ><ScanLine :size="16" aria-hidden="true" />打开检测工作台</RouterLink
    >
  </section>
  <p v-if="loader.loading.value || metadataLoading" role="status">正在读取原图和复核记录…</p>
  <p v-if="checking" role="status">正在核对已保存的复核内容…</p>
  <div v-if="initialError" class="button-row">
    <p role="alert">读取复核结果失败。{{ readFailureMessage(initialError) }}</p>
    <button
      class="button"
      type="button"
      :disabled="checking || loader.loading.value || metadataLoading"
      @click="recheck()"
    >
      <RefreshCw :size="16" aria-hidden="true" />重试核对
    </button>
  </div>
  <CaseAccessNotice
    v-if="view?.context.caseId"
    :case-id="view.context.caseId"
    :location="view.caseLocation"
    :disabled="checking"
    @recheck="recheck()"
  />
  <ReviewEditorPanel
    v-if="view"
    :key="panelVersion"
    ref="panel"
    :context="view.context"
    :lifecycle="view.lifecycle"
    :access="reviewAccess"
    :source="view.source"
    :supported="view.supported"
    :checking="checking"
    :read-error="error"
    :reuse-editor="view.editor"
    :initial-position="view.position"
    @recheck="recheck()"
    @reload="recheck(true)"
  >
    <template #report="state"><slot name="report" v-bind="state" /></template>
  </ReviewEditorPanel>
</template>
<style scoped>
.review-empty {
  display: grid;
  justify-items: center;
  text-align: center;
  gap: var(--space-3);
  padding-block: clamp(24px, 8vh, 96px);
  border-top: 1px solid var(--border);
}

.review-empty img {
  width: clamp(120px, 18vw, 196px);
  height: auto;
  margin-bottom: var(--space-3);
}

.review-empty h2 {
  font-size: 18px;
}

.review-empty p {
  font-size: 14px;
  color: var(--text-secondary);
}

.review-empty p span {
  display: inline-block;
}

.review-empty .button {
  margin-top: var(--space-2);
}
</style>
