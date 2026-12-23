<script setup lang="ts">
import { ScanSearch, X } from '@lucide/vue'
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
  DialogTrigger,
} from 'reka-ui'
import { ref, watch } from 'vue'
import type { PendingUpload } from './usePendingUploads'

const props = defineProps<{ upload: PendingUpload; position: number; needsReupload?: boolean }>()
const opened = ref(false)
const url = ref('')
const failed = ref(false)
watch(opened, (visible, _, onCleanup) => {
  url.value = ''
  failed.value = false
  if (!visible) return
  const localUrl = URL.createObjectURL(props.upload.file)
  url.value = localUrl
  onCleanup(() => URL.revokeObjectURL(localUrl))
})
</script>

<template>
  <DialogRoot v-model:open="opened">
    <DialogTrigger as-child>
      <button
        class="button preview-file"
        type="button"
        :aria-label="`预览第 ${position} 张 ${upload.original_name}${needsReupload ? '，待重传' : ''}`"
      >
        <ScanSearch :size="18" aria-hidden="true" />
        <span class="file-label">
          <span class="file-name">第 {{ position }} 张 · {{ upload.original_name }}</span>
          <small class="muted">
            <strong v-if="needsReupload" class="reupload">待重传</strong
            ><template v-else>预览</template> ·
            <span class="image-size">{{ upload.width }} × {{ upload.height }}</span>
          </small>
        </span>
      </button>
    </DialogTrigger>
    <DialogPortal>
      <DialogOverlay class="modal-overlay" />
      <DialogContent class="preview-dialog upload-preview">
        <div class="drawer-heading">
          <DialogTitle>第 {{ position }} 张影像预览</DialogTitle>
          <DialogClose as-child>
            <button type="button" class="icon-button" aria-label="关闭预览">
              <X :size="18" aria-hidden="true" />
            </button>
          </DialogClose>
        </div>
        <p v-if="failed" role="alert">浏览器未能显示此文件。可关闭预览后重新选择文件。</p>
        <img
          v-else-if="url"
          :src="url"
          :alt="`第 ${position} 张待检测影像`"
          @error="failed = true"
        />
        <DialogDescription class="preview-caption">
          <strong>{{ upload.original_name }}</strong>
          <span>本地文件 · {{ upload.oriented_width }} × {{ upload.oriented_height }}</span>
        </DialogDescription>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.reupload {
  color: var(--notice-text);
}

.preview-file {
  min-width: 0;
  justify-content: flex-start;
  text-align: start;
  white-space: normal;
}

.preview-file svg,
.upload-preview .icon-button {
  flex: none;
}

.file-label {
  display: grid;
  min-width: 0;
  overflow-wrap: anywhere;
}

.file-name {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.image-size {
  white-space: nowrap;
}

.upload-preview {
  width: min(700px, calc(100vw - 32px));
  overflow-wrap: anywhere;
}

.preview-caption {
  display: grid;
  gap: var(--space-1);
  margin: var(--space-3) 0 0;
  font-size: 14px;
  color: var(--text-secondary);
}

.preview-caption strong {
  color: var(--text-primary);
  word-break: break-all;
}

.upload-preview img {
  display: block;
  width: 100%;
  max-height: 60dvh;
  object-fit: contain;
  background: var(--viewer-bg);
  border-radius: var(--radius-md);
}

@media (width <= 420px) {
  .preview-file {
    padding-inline: var(--space-2);
  }
}
</style>
