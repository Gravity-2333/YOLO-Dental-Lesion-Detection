<script setup lang="ts">
import { ClipboardCheck, Trash2, X } from '@lucide/vue'
import {
  DialogRoot,
  DialogPortal,
  DialogOverlay,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from 'reka-ui'
import type { ModelChangeDecision } from './useReviewSession'
defineProps<{ currentModel: string; nextModel: string | null; supported: boolean }>()
const emit = defineEmits<{ choose: [decision: ModelChangeDecision] }>()
</script>
<template>
  <DialogRoot :open="nextModel !== null" @update:open="!$event && emit('choose', 'cancel')">
    <DialogPortal
      ><DialogOverlay class="modal-overlay" />
      <DialogContent class="preview-dialog review-decision">
        <DialogTitle>更换复核模型</DialogTitle>
        <DialogDescription
          >当前模型 {{ currentModel }} 有未提交的草稿，准备切换到
          {{ nextModel }}。</DialogDescription
        >
        <p class="muted">
          提交会保存正式修订。{{
            supported ? '放弃会将当前草稿移入回收站。' : '此工作区暂不支持回收草稿。'
          }}
        </p>
        <div class="button-row">
          <button class="button" @click="emit('choose', 'cancel')">
            <X :size="16" aria-hidden="true" />取消切换
          </button>
          <button class="button button-primary" @click="emit('choose', 'submit')">
            <ClipboardCheck :size="16" aria-hidden="true" />
            提交后切换
          </button>
          <button class="button" :disabled="!supported" @click="emit('choose', 'discard')">
            <Trash2 :size="16" aria-hidden="true" />
            放弃后切换
          </button>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
<style scoped>
.review-decision {
  border: 1px solid var(--border);
  display: grid;
  gap: var(--space-4);
  overflow-wrap: anywhere;
}
</style>
