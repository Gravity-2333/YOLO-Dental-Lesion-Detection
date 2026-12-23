import { computed, onScopeDispose, ref, shallowRef } from 'vue'
import type { components } from '@/shared/api/generated/schema'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import { invalidResponse } from '@/shared/api/validation'
import { createRequestScope } from '@/shared/api/requestScope'
import type { DetectionApi } from './detectionApi'

export type PendingUpload = components['schemas']['UploadReady'] & { file: File }
export type UploadMode = 'append' | 'replace'
type ChosenFile = { file: File; position: number }
type RejectedFile = { position: number; name: string; reason: string }
type UploadSelection = {
  mode: UploadMode | 'reupload'
  candidates: ChosenFile[]
  skipped: RejectedFile[]
}
const maxImages = 50
const maxFileBytes = 20 * 1024 * 1024
const maxBatchBytes = 250 * 1024 * 1024

function rejectionMessages(rejected: RejectedFile[]) {
  return [...rejected]
    .sort((left, right) => left.position - right.position)
    .map(({ name, position, reason }) => `本次第 ${position} 个文件 · ${name}（${reason}）`)
}

export function usePendingUploads(api: Pick<DetectionApi, 'upload'>) {
  const uploads = shallowRef<PendingUpload[]>([])
  const removed = shallowRef<{ index: number; upload: PendingUpload } | null>(null)
  const issues = shallowRef<string[]>([])
  const mode = ref<UploadSelection['mode']>('append')
  // Keep upload identities, not filenames or positions, across removal and undo.
  const unavailable = shallowRef(new Set<string>())
  const reuploadCandidates = computed(() =>
    uploads.value.flatMap(({ file, upload_id }, index) =>
      unavailable.value.has(upload_id) ? [{ file, position: index + 1 }] : [],
    ),
  )
  const reuploadPositions = computed(() => reuploadCandidates.value.map((item) => item.position))
  const needsReupload = computed(() => reuploadCandidates.value.length > 0)
  const busy = ref(false)
  const error = shallowRef<ApiFailure | null>(null)
  const retrySelection = shallowRef<UploadSelection | null>(null)
  const scope = createRequestScope()
  const replacementFailed = computed(
    () =>
      mode.value !== 'append' && uploads.value.length > 0 && !!(issues.value.length || error.value),
  )
  const needsDecision = computed(() => !!retrySelection.value || replacementFailed.value)
  const messages = computed(() => {
    if (!replacementFailed.value) return issues.value
    const action = mode.value === 'reupload' ? '重新上传' : '整批替换'
    return [`${action}未完成，已保留原来的 ${uploads.value.length} 张影像。`, ...issues.value]
  })
  function clearFeedback() {
    retrySelection.value = null
    issues.value = []
    error.value = null
  }
  function reset() {
    scope.dispose()
    busy.value = false
    unavailable.value = new Set()
    uploads.value = []
    removed.value = null
    clearFeedback()
  }
  function remove(id: string) {
    if (busy.value || needsDecision.value) return
    const index = uploads.value.findIndex((upload) => upload.upload_id === id)
    const upload = uploads.value[index]
    if (!upload) return
    removed.value = { index, upload }
    uploads.value = uploads.value.filter((item) => item !== upload)
  }
  function undoRemove() {
    if (busy.value || needsDecision.value || !removed.value) return
    const { index, upload } = removed.value
    const restored = uploads.value.slice()
    restored.splice(index, 0, upload)
    uploads.value = restored
    removed.value = null
    return upload.upload_id
  }
  async function upload(selection: UploadSelection) {
    const { candidates, skipped } = selection
    const ticket = scope.begin()
    clearFeedback()
    busy.value = true
    try {
      const result = ticket.accept(
        await api.upload(
          candidates.map(({ file }) => file),
          ticket.signal,
        ),
      )
      const ready: PendingUpload[] = []
      const rejected = [...skipped]
      for (const item of result.items) {
        const candidate = candidates[item.index]
        if (!candidate) return invalidResponse()
        if (
          item.upload &&
          selection.mode === 'reupload' &&
          item.upload.sha256 !== uploads.value[candidate.position - 1]?.sha256
        )
          rejected.push({
            name: candidate.file.name,
            position: candidate.position,
            reason: '影像内容与原选片不一致，请重新选择文件',
          })
        else if (item.upload) ready.push({ ...item.upload, file: candidate.file })
        else
          rejected.push({
            name: candidate.file.name,
            position: candidate.position,
            reason:
              item.error_code === 'upload_too_large'
                ? '超过文件大小或解码上限，单张最多 20 MiB、4000 万像素'
                : '无法读取为单张 PNG 或 JPEG',
          })
      }
      if (rejected.length) {
        if (selection.mode !== 'append') {
          issues.value = rejectionMessages(rejected)
          return
        }
        issues.value = [
          `本次添加 ${ready.length} 张，${rejected.length} 个文件未加入。`,
          ...rejectionMessages(rejected),
        ]
      }
      if (!ready.length) return
      let next = ready
      if (selection.mode === 'append') next = [...uploads.value, ...ready]
      else if (selection.mode === 'reupload') {
        // Publish replacements together only after every selected file matched.
        next = uploads.value.slice()
        for (const [index, candidate] of candidates.entries()) {
          const replacement = ready[index]
          if (!replacement) return invalidResponse()
          next[candidate.position - 1] = replacement
        }
      }
      if (new Set(next.map((item) => item.upload_id)).size !== next.length) return invalidResponse()
      removed.value = null
      unavailable.value = new Set()
      uploads.value = next
      return ready[0]?.upload_id
    } catch (failure) {
      if (!ticket.isCurrent()) return
      const cause = asApiFailure(failure)
      error.value = cause
      issues.value = rejectionMessages(skipped)
      if (
        ['retry', 'wait', 'check-lease'].includes(cause.recovery) ||
        cause.code === 'context_changed' ||
        cause.code === 'session_action_pending' ||
        cause.kind === 'protocol' ||
        (cause.status ?? 0) >= 500
      )
        retrySelection.value = selection
    } finally {
      if (ticket.isCurrent()) busy.value = false
    }
  }
  function canChoose(nextMode: UploadMode) {
    return (
      !busy.value &&
      !retrySelection.value &&
      (nextMode === 'replace' || (!replacementFailed.value && !needsReupload.value))
    )
  }
  function reupload() {
    if (!needsReupload.value || !canChoose('replace')) return
    mode.value = 'reupload'
    return upload({
      mode: 'reupload',
      candidates: reuploadCandidates.value,
      skipped: [],
    })
  }
  function select(files: readonly File[], nextMode: UploadMode) {
    if (!files.length || !canChoose(nextMode)) return
    mode.value = nextMode
    clearFeedback()
    if (files.length > maxImages) {
      issues.value = [`本次选择了 ${files.length} 个文件，每批最多 ${maxImages} 张。请分批选择。`]
      return
    }
    const candidates: ChosenFile[] = []
    const skipped: RejectedFile[] = []
    for (const [index, file] of files.entries()) {
      const position = index + 1
      if (!file.size) skipped.push({ position, name: file.name, reason: '空文件' })
      else if (file.size > maxFileBytes)
        skipped.push({ position, name: file.name, reason: '超过单张 20 MiB 上限' })
      else candidates.push({ file, position })
    }
    if (!candidates.length || (nextMode === 'replace' && skipped.length)) {
      issues.value = rejectionMessages(skipped)
      return
    }
    const retained = nextMode === 'append' ? uploads.value : []
    if (retained.length + candidates.length > maxImages) {
      issues.value = [
        `选择时已有 ${retained.length} 张，再添加 ${candidates.length} 张将超过每批 ${maxImages} 张上限。`,
        ...rejectionMessages(skipped),
      ]
      return
    }
    const totalBytes =
      retained.reduce((sum, item) => sum + item.file.size, 0) +
      candidates.reduce((sum, item) => sum + item.file.size, 0)
    if (totalBytes > maxBatchBytes) {
      issues.value = [
        '合计大小超过每批 250 MiB 上限。请减少本次选择的文件。',
        ...rejectionMessages(skipped),
      ]
      return
    }
    return upload({ candidates, mode: nextMode, skipped })
  }
  function retry() {
    if (!busy.value && retrySelection.value) return upload(retrySelection.value)
  }
  onScopeDispose(reset)
  return {
    uploads,
    removed,
    messages,
    busy,
    error,
    retrySelection,
    replacementFailed,
    needsDecision,
    needsReupload,
    reuploadPositions,
    markUnavailable(ordinals?: readonly number[]) {
      unavailable.value = new Set(
        uploads.value
          .filter((_, index) => !ordinals || ordinals.includes(index))
          .map((upload) => upload.upload_id),
      )
    },
    reupload,
    canChoose,
    clearFeedback,
    reset,
    select,
    remove,
    undoRemove,
    retry,
  }
}
