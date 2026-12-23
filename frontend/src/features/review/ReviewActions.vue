<script setup lang="ts">
import { ClipboardCheck, RefreshCw, RotateCcw, Trash2 } from '@lucide/vue'
import { computed, nextTick, shallowRef, useTemplateRef } from 'vue'
import type { FormalResult } from './reviewCommitChecks'
import type { ReviewSession } from './useReviewSession'
import type { SyncPhase } from './draftSynchronizer'
import { readFailureMessage, type ApiFailure } from '@/shared/api/errors'
const props = defineProps<{
  session: ReviewSession | null
  canWrite: boolean
  revision: Readonly<FormalResult['revision']> | null
  hasDraft: boolean
  supported: boolean
  checking: boolean
  readError: ApiFailure | null
  readBlocked: boolean
}>()
const emit = defineEmits<{ discard: []; restore: []; recheck: []; reload: [] }>()
const needsRecheck = computed(() => props.canWrite && (!props.session || props.session.stale.value))
const recheckDisabled = computed(() => props.checking || props.readBlocked)
const summary = useTemplateRef<HTMLElement>('summary')
const primary = useTemplateRef<HTMLElement>('primary')
const retryButton = useTemplateRef<HTMLButtonElement>('retryButton')
function focusRecovery() {
  const target = primary.value?.querySelector<HTMLButtonElement>('button:enabled') ?? summary.value
  target?.focus()
}
async function save(action: () => Promise<boolean>) {
  const trigger = document.activeElement
  const completed = await action()
  await nextTick()
  if (document.activeElement !== document.body && document.activeElement !== trigger) return
  // An extra Enter after a successful draft retry must not publish a formal revision.
  if (completed) summary.value?.focus()
  else focusRecovery()
}
defineExpose({
  focusRecovery,
  focusReadResult: () => (retryButton.value ?? summary.value)?.focus({ preventScroll: true }),
})
const syncLabels: Record<SyncPhase, string> = {
  saved: '草稿已同步',
  waiting: '草稿等待同步',
  saving: '正在同步草稿',
  uncertain: '草稿同步结果待核对',
  failed: '草稿同步失败',
  conflict: '草稿同步受阻',
  stale: '草稿同步已暂停',
  disposed: '草稿同步已停止',
}
const sync = computed(() => props.session?.syncState.value)
const retryableDraft = computed(() => !!props.session?.retryableDraft.value)
const lastRetryFailure = shallowRef<ApiFailure | null>(null)
async function retryDraft() {
  const session = props.session
  if (!session) return false
  lastRetryFailure.value = null
  const saved = await session.retryDraft()
  if (!saved) lastRetryFailure.value = session.syncState.value.error
  return saved
}
const lifecycleDisabled = computed(
  () =>
    !props.session ||
    props.session.locked.value ||
    props.checking ||
    !!props.readError ||
    !props.supported ||
    retryableDraft.value ||
    sync.value?.phase === 'conflict',
)
const syncFailure = computed(() =>
  retryableDraft.value || sync.value?.phase === 'conflict' ? sync.value?.error : null,
)
const showConflictReload = computed(
  () =>
    props.canWrite &&
    !needsRecheck.value &&
    ((sync.value?.phase === 'conflict' && syncFailure.value?.code === 'revision_conflict') ||
      (props.session?.phase.value === 'conflict' &&
        props.session.error.value?.code === 'revision_conflict')),
)
const recovery = computed(() => props.session?.recoveryFamily.value)
const pendingStatus = computed(() => {
  const phase = props.session?.phase.value
  if (phase === 'conflict') return '复核版本需要重新核对'
  if (recovery.value === 'submit') {
    if (phase === 'committed-unconfirmed') return '复核已提交，草稿状态待核对'
    return '复核提交结果待核对'
  }
  if (recovery.value === 'lifecycle')
    return phase === 'not-applied' ? '上次草稿操作未受理' : '草稿放弃或恢复结果待核对'
  return ''
})
const syncLabel = computed(() => {
  const session = props.session
  if (!session) return ''
  if (session.active.value === 'retry-draft') return '正在核对草稿'
  if (session.active.value === 'submit') return '正在提交复核'
  return syncLabels[session.syncState.value.phase]
})
const displayedResult = computed(() => {
  if (props.hasDraft) return '存在未提交复核'
  return props.revision ? '当前画面与正式结果一致' : '当前画面与原始结果一致'
})
</script>
<template>
  <section class="panel review-actions" aria-label="复核保存状态">
    <div ref="summary" class="save-summary" tabindex="-1">
      <p v-if="readError" role="alert">
        {{ readFailureMessage(readError) }} 当前仍显示上次打开的画面。
      </p>
      <p v-else-if="needsRecheck" role="status">已获得编辑权限，核对已保存内容后可继续复核。</p>
      <p v-else-if="!session || session.stale.value" role="status">当前只读浏览。</p>
      <p v-else-if="pendingStatus" role="status">{{ pendingStatus }}</p>
      <p v-else role="status">{{ syncLabel }} · {{ displayedResult }}</p>
      <p v-if="(!session || session.stale.value) && hasDraft" class="muted">
        当前画面包含未提交的复核修改。
      </p>
      <p v-if="revision" class="muted">
        <template v-if="recovery === 'submit' && session?.phase.value === 'uncertain'"
          >上次核对的</template
        >正式版本 {{ revision.revision_id.slice(0, 8) }} ·
        {{ revision.all_confirmed ? '已全部确认' : '未全部确认' }}
      </p>
      <p v-if="session?.source.value" class="muted">
        {{
          session.source.value.from_older_version
            ? '当前草稿恢复自旧版本内容，正式结果尚未改变。'
            : '当前草稿由回收记录恢复，仍需提交复核。'
        }}
      </p>
      <p v-if="!supported" class="muted">当前工作区未启用草稿回收，放弃和恢复暂不可用。</p>
      <p
        v-if="sync?.phase === 'uncertain' && lastRetryFailure && sync.error === lastRetryFailure"
        role="alert"
      >
        重试后仍无法确认草稿是否已保存。当前修改保留在本页，请稍后再试。
      </p>
      <p v-else-if="sync?.phase === 'uncertain'" role="alert">
        重试会先核对主机记录，再同步当前画面的草稿。正式提交需另行确认。
      </p>
      <p v-else-if="syncFailure" role="alert">{{ syncFailure.message }}</p>
      <p v-if="recovery === 'submit' && session?.phase.value === 'uncertain'" role="alert">
        主机可能已收到复核。重试会先核对正式版本，已保存的内容不会重复提交。
      </p>
      <p
        v-else-if="session?.error.value && session.error.value.code !== syncFailure?.code"
        role="alert"
      >
        {{ session.error.value.message }}
      </p>
    </div>
    <div v-if="canWrite || readError" ref="primary" class="save-primary">
      <template v-if="readError && !retryableDraft">
        <button
          ref="retryButton"
          class="button button-primary"
          type="button"
          :disabled="recheckDisabled"
          @click="emit('recheck')"
        >
          <RefreshCw :size="16" aria-hidden="true" />重试核对
        </button>
        <button
          v-if="readError.code === 'revision_conflict'"
          class="button"
          type="button"
          :disabled="recheckDisabled"
          @click="emit('reload')"
        >
          重新加载服务端草稿
        </button>
      </template>
      <button
        v-else-if="needsRecheck"
        class="button button-primary"
        type="button"
        :disabled="recheckDisabled"
        @click="emit('recheck')"
      >
        <RefreshCw :size="16" aria-hidden="true" />重新核对已保存内容
      </button>
      <button
        v-else-if="session && retryableDraft"
        class="button button-primary"
        type="button"
        :disabled="checking || session.locked.value || sync?.inFlight"
        @click="save(retryDraft)"
      >
        <RefreshCw :size="16" aria-hidden="true" />核对并重试草稿同步
      </button>
      <button
        v-else-if="showConflictReload"
        class="button button-primary"
        type="button"
        :disabled="recheckDisabled"
        @click="emit('reload')"
      >
        <RefreshCw :size="16" aria-hidden="true" />重新加载服务端草稿
      </button>
      <button
        v-else-if="session && recovery === 'submit'"
        class="button button-primary"
        type="button"
        :disabled="checking"
        @click="save(session.retrySubmit)"
      >
        <RefreshCw :size="16" aria-hidden="true" />核对并重试提交
      </button>
      <button
        v-else-if="session && recovery === 'lifecycle'"
        class="button button-primary"
        type="button"
        :disabled="checking"
        @click="save(session.checkLifecycle)"
      >
        <RefreshCw :size="16" aria-hidden="true" />核对放弃/恢复状态
      </button>
      <button
        v-else
        class="button button-primary"
        :disabled="!session || session.locked.value || checking || !session.hasReviewDraft.value"
        @click="session && save(session.submit)"
      >
        <ClipboardCheck :size="16" aria-hidden="true" />
        提交复核
      </button>
      <button
        v-if="session && recovery === 'lifecycle' && session.phase.value === 'not-applied'"
        class="button"
        type="button"
        :disabled="checking"
        @click="save(session.retryLifecycle)"
      >
        重试未受理操作
      </button>
    </div>
    <details v-show="!readError || retryableDraft" class="save-maintenance">
      <summary>草稿与同步选项</summary>
      <div class="maintenance-grid">
        <button class="button" :disabled="lifecycleDisabled || !hasDraft" @click="emit('discard')">
          <Trash2 :size="16" aria-hidden="true" />
          放弃本模型草稿
        </button>
        <button class="button" :disabled="lifecycleDisabled || hasDraft" @click="emit('restore')">
          <RotateCcw :size="16" aria-hidden="true" />
          恢复最近放弃草稿
        </button>
        <button
          v-if="!needsRecheck && !readError"
          class="button"
          :disabled="recheckDisabled || retryableDraft"
          @click="emit('recheck')"
        >
          <RefreshCw :size="16" aria-hidden="true" />
          重新核对已保存内容
        </button>
        <button
          v-if="!showConflictReload && (!readError || retryableDraft)"
          class="button"
          :disabled="recheckDisabled"
          @click="emit('reload')"
        >
          <RefreshCw :size="16" aria-hidden="true" />
          重新加载服务端草稿
        </button>
      </div>
    </details>
  </section>
</template>
<style scoped>
.review-actions {
  padding: var(--space-4) var(--space-5);
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-3) var(--space-5);
  margin-bottom: var(--space-4);
}

.save-summary {
  display: grid;
  gap: var(--space-1);
  font-size: 14px;
}

.save-summary .muted {
  font-size: 12px;
}

.save-primary .button {
  min-width: 120px;
}

.save-primary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.save-maintenance {
  grid-column: 1 / -1;
  border-top: 1px solid var(--border);
  padding-top: var(--space-2);
}

summary {
  width: fit-content;
  cursor: pointer;
  padding: var(--space-1) 0;
  color: var(--text-secondary);
  font-size: 13px;
}

.maintenance-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
  margin-top: var(--space-3);
}

.maintenance-grid .button {
  justify-content: flex-start;
  white-space: normal;
  text-align: left;
}

@media (width <= 600px) {
  .review-actions {
    grid-template-columns: minmax(0, 1fr);
    padding: var(--space-4);
  }

  .save-primary .button {
    width: 100%;
  }

  .maintenance-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
