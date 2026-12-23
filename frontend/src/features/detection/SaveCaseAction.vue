<script setup lang="ts">
import { RefreshCw, Save } from '@lucide/vue'
import { computed, ref, shallowRef, watch } from 'vue'
import {
  DialogRoot,
  DialogTrigger,
  DialogPortal,
  DialogOverlay,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogClose,
} from 'reka-ui'
import type { DetectionApi } from './detectionApi'
import { useWriteCommand } from './useWriteCommand'

const props = defineProps<{
  api: DetectionApi
  writable: boolean
  taskId: string
  imageId: string
  modelId: string
  alreadySaved: boolean
  restricted: boolean
  imageNumber: number
  remainingModels: string[]
  pendingReadback: boolean
  checking: boolean
}>()
const emit = defineEmits<{
  saved: [caseId: string]
  lock: [locked: boolean]
  refresh: []
  recycled: []
}>()
const open = ref(false)
const title = ref('')
const note = ref('')
const difference = shallowRef<{ title: string; note: string } | null>(null)
const localText = ref<HTMLTextAreaElement | null>(null)
const entered = computed(() => [title.value, note.value].filter(Boolean).join('\n'))
const partial = computed(() => props.remainingModels.length > 0)
const command = useWriteCommand(props.api.save)
const needsDraftChoice = computed(() => command.error.value?.code === 'draft_pending')
watch(
  () => props.restricted,
  (restricted) => {
    if (!restricted && command.error.value?.code === 'case_recycled') command.error.value = null
  },
)
watch(
  computed(() => open.value || command.locked.value),
  (value) => emit('lock', value),
)
async function save(preserveDraft = false, retry = false) {
  if (!props.writable || props.restricted || difference.value) return
  const result = retry
    ? await command.retry()
    : await command.execute({
        task_id: props.taskId,
        image_id: props.imageId,
        model_id: props.modelId,
        title: props.alreadySaved ? '' : title.value,
        note: props.alreadySaved ? '' : note.value,
        preserve_draft: preserveDraft,
      })
  if (result) {
    // Only the first save can set metadata. A different tab may have saved this image first.
    if (
      (title.value && title.value !== result.title) ||
      (note.value && note.value !== result.note)
    ) {
      difference.value = { title: result.title, note: result.note }
      open.value = true
    } else closeReceipt()
    emit('saved', result.case_id)
  } else if (command.error.value?.code === 'case_recycled') emit('recycled')
}
function closeReceipt() {
  open.value = false
  difference.value = null
  title.value = ''
  note.value = ''
}
function selectText() {
  localText.value?.focus()
  localText.value?.select()
}
</script>

<template>
  <button
    v-if="pendingReadback && !difference"
    class="button"
    type="button"
    :disabled="checking"
    @click="emit('refresh')"
  >
    <RefreshCw :size="16" aria-hidden="true" />核对保存状态
  </button>
  <DialogRoot v-else v-model:open="open">
    <DialogTrigger as-child
      ><button
        class="button"
        type="button"
        :disabled="restricted && !command.uncertain.value && !difference"
      >
        <Save :size="16" aria-hidden="true" />
        {{
          difference
            ? '查看未写入内容'
            : command.uncertain.value
              ? '查看待确认的保存'
              : partial
                ? '补存其余模型'
                : alreadySaved
                  ? '核对并保存病例'
                  : '保存病例'
        }}
      </button></DialogTrigger
    >
    <DialogPortal
      ><DialogOverlay class="modal-overlay" />
      <DialogContent v-if="difference" class="preview-dialog save-dialog">
        <DialogTitle>影像 {{ imageNumber }} 已有病例</DialogTitle>
        <DialogDescription class="dialog-description" role="alert">
          检测结果已保存。与已有病例不同的标题或备注未写入，关闭前可复制本次填写的内容。
        </DialogDescription>
        <div class="stored-text">
          <h3>{{ difference.title || '未命名病例' }}</h3>
          <p>{{ difference.note || '已有病例无备注' }}</p>
        </div>
        <label>
          本次填写的内容
          <textarea ref="localText" :value="entered" rows="4" readonly />
        </label>
        <div class="button-row">
          <button class="button" type="button" @click="selectText">选中本次填写内容</button>
          <button class="button button-primary" type="button" @click="closeReceipt">
            已核对，关闭
          </button>
        </div>
      </DialogContent>
      <DialogContent v-else class="preview-dialog save-dialog">
        <DialogTitle>{{ partial ? '补存此影像的其余模型' : '保存当前影像病例' }}</DialogTitle>
        <DialogDescription class="dialog-description">
          <template v-if="partial"
            >将影像 {{ imageNumber }} 的 {{ remainingModels.join('、') }} 保存到已有病例。</template
          >
          <template v-else>保存影像 {{ imageNumber }} 的所有可用模型结果。</template>
          原始结果、正式修订和未提交的草稿分别保留。
        </DialogDescription>
        <p v-if="alreadySaved" class="muted">
          沿用病例已有的标题和备注。{{ entered ? '本页填写的文字不会覆盖原有内容。' : '' }}
        </p>
        <template v-if="!alreadySaved || entered">
          <label
            >标题（选填）<input
              v-model="title"
              :readonly="alreadySaved"
              :disabled="command.locked.value"
          /></label>
          <label
            >备注（选填）<textarea
              v-model="note"
              rows="3"
              :readonly="alreadySaved"
              :disabled="command.locked.value"
            />
          </label>
        </template>
        <details class="identifiers">
          <summary>查看任务与影像编号</summary>
          <p>任务 {{ taskId }}</p>
          <p>影像 {{ imageId }}</p>
        </details>
        <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
        <p v-if="needsDraftChoice">
          要保存本次修改，请先取消并提交复核。也可以保留草稿，只保存上次正式结果。没有正式版本时保存未经复核的原始结果。
        </p>
        <p v-if="command.uncertain.value">
          保存结果尚不明确。之前填写的内容已保留，请在有编辑权限时重试。
        </p>
        <p v-if="restricted" class="muted">请先关闭窗口，在工作台核对病例状态。</p>
        <p v-else-if="!writable" class="muted">当前只读，请先恢复编辑权限。</p>
        <div class="button-row">
          <DialogClose class="button">{{
            command.uncertain.value ? '暂时关闭' : '取消'
          }}</DialogClose>
          <button
            v-if="command.uncertain.value"
            class="button button-primary"
            type="button"
            :disabled="!writable || restricted || command.busy.value"
            @click="save(false, true)"
          >
            重试原保存请求
          </button>
          <button
            v-else-if="needsDraftChoice"
            class="button button-primary"
            type="button"
            :disabled="!writable || restricted || command.busy.value"
            @click="save(true)"
          >
            仅保存原始/上次正式结果并保留草稿
          </button>
          <button
            v-else
            class="button button-primary"
            type="button"
            :disabled="!writable || restricted || command.busy.value"
            @click="save()"
          >
            <Save :size="16" aria-hidden="true" />
            {{ command.busy.value ? '正在保存…' : partial ? '补存其余模型' : '保存病例' }}
          </button>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.save-dialog {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
}

.save-dialog .dialog-description {
  margin-bottom: 0;
  overflow-wrap: anywhere;
}

.stored-text {
  padding: var(--space-3);
  background: var(--surface-muted);
  border-radius: var(--radius-md);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.identifiers {
  color: var(--text-secondary);
  font-size: 14px;
  overflow-wrap: anywhere;
}

.identifiers summary {
  cursor: pointer;
  padding-block: var(--space-2);
}

label {
  display: grid;
  gap: var(--space-1);
  font-size: 14px;
}

input,
textarea {
  width: 100%;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: var(--space-2);
  min-height: 44px;
  background: var(--surface);
  color: var(--text-primary);
}
</style>
