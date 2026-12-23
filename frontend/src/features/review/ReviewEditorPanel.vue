<script setup lang="ts">
import { computed, nextTick, onScopeDispose, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import ReviewToolbar from './ReviewToolbar.vue'
import ReviewCanvas from './ReviewCanvas.vue'
import ReviewBoxInspector from './ReviewBoxInspector.vue'
import ReviewActions from './ReviewActions.vue'
import ReviewDecisionDialog from './ReviewDecisionDialog.vue'
import { createReviewEditor, type ReviewEditor } from './reviewCommands'
import { contentKey, documentFromSeed } from './reviewDocument'
import { useReviewSession, type ModelChangeDecision } from './useReviewSession'
import { useReviewNavigation } from './useReviewNavigation'
import { createRequestScope } from '@/shared/api/requestScope'
import { resourceId } from '@/shared/resourceId'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import type { ReviewContext } from './reviewContextApi'
import type { RecoverySource, ReviewLifecycleApi } from './reviewLifecycleApi'
import type { SyncAccess } from './draftSynchronizer'
import type { Rectangle } from './types'
import type { ReviewReadingPosition } from './useReviewViewport'

const props = defineProps<{
  context: ReviewContext & { image: HTMLImageElement }
  lifecycle: ReviewLifecycleApi
  access: SyncAccess
  source: RecoverySource | null
  supported: boolean
  checking: boolean
  readError: ApiFailure | null
  reuseEditor: ReviewEditor | null
  initialPosition: ReviewReadingPosition | null
}>()
const emit = defineEmits<{ recheck: []; reload: [] }>()
const access = computed(() => props.access)
const readonlyEditor =
  props.reuseEditor ??
  createReviewEditor(
    {
      ...props.context.original,
      predictions: props.context.original.predictions.map((p) => ({ ...p })),
    },
    props.context.draft ?? props.context.formal ?? undefined,
  )
const session = props.access.canWrite
  ? useReviewSession({
      api: props.context.api,
      lifecycle: props.lifecycle,
      initial: props.context.draft ?? undefined,
      formal: props.context.formal,
      initialSource: props.source,
      editor: readonlyEditor,
      access,
    })
  : null
const document = computed(() => session?.document.value ?? readonlyEditor.snapshot())
const formal = computed(() => (session ? session.formal.value : props.context.formal))
const hasDraft = computed(() =>
  session
    ? session.hasReviewDraft.value
    : contentKey(document.value) !==
      contentKey(documentFromSeed(props.context.api.original, props.context.formal ?? undefined)),
)
const exportLocked = ref(false)
const reportSource = computed(() => {
  return {
    task_id: props.context.selection.taskId,
    image_id: props.context.selection.imageId,
    model_id: props.context.selection.modelId,
    target: formal.value
      ? { source: 'reviewed' as const, revision_id: formal.value.revision.revision_id }
      : { source: 'raw' as const, raw_version: props.context.original.raw_version },
  }
})
const editable = computed(
  () =>
    !!session &&
    !session.locked.value &&
    !props.readError &&
    !props.checking &&
    !restoreLoading.value &&
    !exportLocked.value,
)
const previousSelection = props.initialPosition?.selected
const selected = ref<string | null>(
  previousSelection === null || document.value.boxes.some((box) => box.box_id === previousSelection)
    ? (previousSelection ?? null)
    : (document.value.boxes[0]?.box_id ?? null),
)
const selectedIndex = computed(() =>
  document.value.boxes.findIndex((box) => box.box_id === selected.value),
)
const pendingCount = computed(() => document.value.boxes.filter((box) => !box.confirmed).length)
function selectInView(id: string | null) {
  selected.value = id
  void nextTick(() => canvas.value?.reveal?.())
}
watch(document, (next, previous) => {
  if (!selected.value || selectedIndex.value >= 0) return
  const previousIndex = previous.boxes.findIndex((box) => box.box_id === selected.value)
  selectInView(
    next.boxes[Math.min(Math.max(0, previousIndex), next.boxes.length - 1)]?.box_id ?? null,
  )
})
const tool = ref<'select' | 'draw' | 'pan'>('select'),
  geometry = ref(false),
  localError = ref('')
const canvas = shallowRef<InstanceType<typeof ReviewCanvas> | null>(null)
const actions = useTemplateRef<InstanceType<typeof ReviewActions>>('actions')
const pendingModel = ref<string | null>(null)
const restoreLoading = ref(false)
const draftBlocked = computed(
  () => session?.retryableDraft.value || session?.syncState.value.phase === 'conflict',
)
const readBlocked = computed(() => {
  const sync = session?.syncState.value
  const phase = session?.phase.value
  return (
    exportLocked.value ||
    restoreLoading.value ||
    session?.active.value != null ||
    !!sync?.inFlight ||
    sync?.phase === 'waiting' ||
    (!session?.stale.value &&
      (phase === 'uncertain' || phase === 'committed-unconfirmed' || phase === 'not-applied'))
  )
})
const restoreScope = createRequestScope()
onScopeDispose(() => restoreScope.dispose())
let answer: ((value: ModelChangeDecision) => void) | null = null
function choose(value: ModelChangeDecision) {
  pendingModel.value = null
  answer?.(value)
  answer = null
}
if (session)
  useReviewNavigation(
    session,
    (nextModel) =>
      new Promise((resolve) => {
        answer?.('cancel')
        answer = resolve
        pendingModel.value = nextModel
      }),
    () => exportLocked.value,
  )
onScopeDispose(() => choose('cancel'))
const router = useRouter()
async function model(id: string) {
  if (draftBlocked.value) return
  const next = props.context.models.find((entry) => entry.model_id === id)
  if (next)
    await router.push({
      path: '/review',
      state: { workbenchPosition: router.options.history.state.workbenchPosition ?? null },
      query: {
        ...(props.context.selection.caseId ? { case: props.context.selection.caseId } : {}),
        patient: props.context.selection.patientId,
        task: props.context.selection.taskId,
        image: props.context.selection.imageId,
        model: next.model_id,
        raw: next.raw_version,
      },
    })
}
function apply(command: (editor: ReviewEditor) => boolean) {
  if (!editable.value) return false
  localError.value = ''
  try {
    return session?.apply(command) ?? false
  } catch {
    localError.value = '操作未生效，请检查坐标和所选框。'
    return false
  }
}
function change(id: string, rectangle: Rectangle) {
  apply((editor) => editor.setRectangle(id, rectangle))
}
function stepHistory(direction: 'undo' | 'redo') {
  const previous = new Set(document.value.boxes)
  if (!apply((editor) => editor[direction]())) return
  // Unchanged boxes are shared between immutable editor snapshots.
  const changed = document.value.boxes.filter((box) => !previous.has(box))
  if (changed.length === 1 && changed[0]) selectInView(changed[0].box_id)
}
function addManual(rectangle: Rectangle) {
  apply((editor) => {
    const id = resourceId()
    const added = editor.addManual('Caries', rectangle, id)
    if (added) selected.value = id
    return added
  })
}
function restoreAll() {
  if (window.confirm('恢复全部原始框并移除人工框？此操作可撤销。'))
    apply((editor) => editor.restoreAll(true))
}
function submitFromReport() {
  if (draftBlocked.value) return actions.value?.focusRecovery()
  return session?.submit()
}
function discard() {
  if (draftBlocked.value) return
  if (window.confirm('放弃本模型草稿并移入回收站？只保留最近一次放弃记录。'))
    void session?.discard(true)
}
async function restore() {
  if (!session || !editable.value || !props.supported || draftBlocked.value) return
  const ticket = restoreScope.begin()
  restoreLoading.value = true
  try {
    const trash = ticket.accept(await props.lifecycle.discarded(ticket.signal))
    if (session.locked.value || props.checking) return
    if (window.confirm('将最近一次放弃的内容恢复为新草稿？当前正式结果不会改变。'))
      await session.restore(trash.snapshot_id, true)
  } catch (cause) {
    if (ticket.isCurrent()) localError.value = asApiFailure(cause).message
  } finally {
    if (ticket.isCurrent()) restoreLoading.value = false
  }
}
function navigate(offset: number, pendingOnly = false) {
  const boxes = document.value.boxes
  let index = selectedIndex.value
  if (index < 0 && offset < 0) index = 0
  for (let step = 0; step < boxes.length; step++) {
    index = (index + offset + boxes.length) % boxes.length
    const box = boxes[index]
    if (box && (!pendingOnly || !box.confirmed)) {
      selectInView(box.box_id)
      return
    }
  }
}
defineExpose({
  readBlocked: (replace: boolean) =>
    readBlocked.value || (!replace && !!session?.retryableDraft.value),
  matchesSavedState(context: ReviewContext, recovered: RecoverySource | null) {
    const sync = session?.syncState.value
    return (
      !!session &&
      !session.stale.value &&
      !session.error.value &&
      !session.recoveryFamily.value &&
      sync?.phase === 'saved' &&
      sync.revision === (context.draft?.draft_revision ?? 0) &&
      (formal.value?.revision.revision_id ?? null) ===
        (context.formal?.revision.revision_id ?? null) &&
      JSON.stringify(session.source.value) === JSON.stringify(recovered)
    )
  },
  focusReadResult: () => actions.value?.focusReadResult(),
  readingPosition: (): ReviewReadingPosition => ({
    selected: selected.value,
    zoom: canvas.value?.readingZoom?.() ?? null,
  }),
  // A read-only snapshot has no local edits to protect when the server version changes.
  currentEditor: () => session?.binding.value.editor ?? props.reuseEditor,
  needsWarning: () => exportLocked.value || (session?.needsUnloadWarning.value ?? false),
})
</script>
<template>
  <ReviewActions
    ref="actions"
    :session="session"
    :can-write="access.canWrite"
    :revision="formal?.revision ?? null"
    :has-draft="hasDraft"
    :supported="supported"
    :read-error="readError"
    :read-blocked="readBlocked"
    :checking="checking || restoreLoading || exportLocked"
    @discard="discard"
    @restore="restore"
    @recheck="emit('recheck')"
    @reload="emit('reload')"
  />
  <p v-if="!session && source" class="muted">
    {{ source.from_older_version ? '此草稿恢复自旧版本内容。' : '此草稿来自回收记录。' }}
  </p>
  <p v-if="localError" role="alert">{{ localError }}</p>
  <div class="review-grid">
    <div>
      <ReviewToolbar
        :models="context.models"
        :model-id="context.selection.modelId"
        :tool="tool"
        :geometry="geometry"
        :editable="editable"
        :locked="
          checking ||
          !!readError ||
          restoreLoading ||
          exportLocked ||
          draftBlocked ||
          !!session?.locked.value
        "
        :selected-index="selectedIndex"
        :box-count="document.boxes.length"
        :pending-count="pendingCount"
        :undo="session?.history.value.undo ?? 0"
        :redo="session?.history.value.redo ?? 0"
        @model="model"
        @tool="tool = $event"
        @fit="canvas?.fit()"
        @zoom="canvas?.zoom($event)"
        @focus="canvas?.focus()"
        @navigate="navigate"
        @undo="stepHistory('undo')"
        @redo="stepHistory('redo')"
        @confirm-all="apply((editor) => editor.confirmAll())"
        @restore-all="restoreAll"
      />
      <ReviewCanvas
        ref="canvas"
        :document="document"
        :image="context.image"
        :size="context.original"
        :initial-zoom="initialPosition?.zoom"
        :selected="selected"
        :tool="tool"
        :editable="editable"
        @select="selected = $event"
        @change="change"
        @add="addManual"
        @error="localError = $event"
        @capability="geometry = $event"
      />
      <p v-if="!session || session.stale.value" class="muted">
        只读浏览时可以选择病灶、平移和缩放影像。
      </p>
      <p v-else class="muted">
        {{
          geometry
            ? '矩形按原始图像坐标保存。人工框没有模型分数。'
            : '当前输入方式只提供浏览、确认、排除和改类，几何编辑请使用电脑鼠标。'
        }}
      </p>
    </div>
    <ReviewBoxInspector
      :document="document"
      :selected="selected"
      :editable="editable"
      :confidence="
        (box) =>
          box.source === 'model'
            ? (context.original.predictions.find((p) => p.raw_box_id === box.raw_box_id)
                ?.confidence ?? null)
            : null
      "
      @select="selectInView"
      @category="(id, category) => apply((editor) => editor.setCategory(id, category))"
      @confirm="(id) => apply((editor) => editor.confirmBox(id))"
      @include="(id, included) => apply((editor) => editor.setIncluded(id, included))"
      @restore="(id) => apply((editor) => editor.restoreBox(id))"
    />
  </div>
  <ReviewDecisionDialog
    :current-model="context.selection.modelId"
    :next-model="pendingModel"
    :supported="supported"
    @choose="choose"
  />
  <slot
    name="report"
    :source="reportSource"
    :has-draft="hasDraft"
    :disabled="checking || !!readError || restoreLoading || !session || session.locked.value"
    :set-lock="
      (value: boolean) => {
        exportLocked = value
      }
    "
    :submit-review="submitFromReport"
  />
</template>
<style scoped>
.review-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 290px;
  gap: var(--space-5);
  align-items: start;
}

@media (width <= 1180px) {
  .review-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
