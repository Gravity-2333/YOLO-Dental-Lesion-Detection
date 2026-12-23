<script setup lang="ts">
import { X } from '@lucide/vue'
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

withDefaults(defineProps<{ text: string; primary?: boolean }>(), { primary: false })
</script>

<template>
  <DialogRoot>
    <DialogTrigger as-child>
      <button type="button" class="button" :class="{ 'button-primary': primary }">
        <slot />{{ text }}
      </button>
    </DialogTrigger>
    <DialogPortal>
      <DialogOverlay class="modal-overlay" />
      <DialogContent class="preview-dialog">
        <div class="drawer-heading">
          <DialogTitle>预览说明</DialogTitle
          ><DialogClose class="icon-button" aria-label="关闭说明">
            <X :size="20" aria-hidden="true" />
          </DialogClose>
        </div>
        <DialogDescription class="dialog-description">
          预览模式不连接工作区。要检测影像或保存病例，请登录正式工作区。
        </DialogDescription>
        <DialogClose class="button button-primary"> 知道了 </DialogClose>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
