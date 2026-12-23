<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { storeToRefs } from 'pinia'
import { CircleHelp, Eye, Menu, ScanLine, X } from '@lucide/vue'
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
import { useLayoutStore } from './layoutStore'
import AppNavigation from './AppNavigation.vue'
import PreviewAction from '@/shared/ui/PreviewAction.vue'
import { provideBatchSelections } from '@/features/reports/batchSelectionDrafts'

provideBatchSelections()
const layout = useLayoutStore()
const { navigationOpen } = storeToRefs(layout)
const isPreview = __APP_MODE__ === 'layout-preview'
</script>

<template>
  <a class="skip-link" href="#main-content">跳到主要内容</a>
  <div class="app-shell">
    <aside class="desktop-rail">
      <RouterLink class="brand" to="/workbench" aria-label="牙齿病变辅助识别工作台">
        <ScanLine :size="25" aria-hidden="true" />
        <strong>牙片工作区</strong>
      </RouterLink>
      <AppNavigation />
    </aside>
    <div class="main-shell">
      <header class="topbar">
        <div class="topbar-start">
          <DialogRoot v-model:open="navigationOpen">
            <DialogTrigger as-child>
              <button class="icon-button mobile-menu" type="button" aria-label="打开导航">
                <Menu :size="21" aria-hidden="true" />
              </button>
            </DialogTrigger>
            <DialogPortal>
              <DialogOverlay class="modal-overlay" />
              <DialogContent class="navigation-drawer">
                <div class="drawer-heading">
                  <DialogTitle>牙片工作区</DialogTitle
                  ><DialogClose class="icon-button" aria-label="关闭导航">
                    <X :size="20" aria-hidden="true" />
                  </DialogClose>
                </div>
                <DialogDescription class="sr-only">选择要打开的页面。</DialogDescription>
                <AppNavigation @navigate="navigationOpen = false" />
              </DialogContent>
            </DialogPortal>
          </DialogRoot>
        </div>
        <slot name="workspace-status">
          <div v-if="isPreview" class="preview-band">
            <Eye :size="16" aria-hidden="true" />
            <span>预览模式不会读取、上传或保存真实病例。</span>
          </div>
        </slot>
        <div class="topbar-actions">
          <slot name="session-controls">
            <PreviewAction text="预览说明">
              <CircleHelp :size="18" aria-hidden="true" />
            </PreviewAction>
          </slot>
        </div>
      </header>
      <main id="main-content" class="main-content" tabindex="-1">
        <slot />
      </main>
      <footer class="app-footer">本结果仅供辅助参考，不能替代专业牙科医生诊断。</footer>
    </div>
  </div>
</template>

<style scoped src="./app-shell.css" />
