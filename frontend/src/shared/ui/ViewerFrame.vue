<script setup lang="ts">
import { ref } from 'vue'
import { Image, Maximize, ZoomIn, ZoomOut } from '@lucide/vue'
import PreviewAction from './PreviewAction.vue'

withDefaults(defineProps<{ title?: string; review?: boolean }>(), {
  title: '影像查看',
  review: false,
})
const activeView = ref('规范原图')
const views = ['规范原图', '实际入模图', '检测结果图']
</script>

<template>
  <section class="viewer" :aria-label="title">
    <div class="viewer-top">
      <div class="viewer-tabs" role="group" aria-label="影像视图">
        <button
          v-for="view in views"
          :key="view"
          type="button"
          :aria-pressed="activeView === view"
          :class="{ selected: activeView === view }"
          @click="activeView = view"
        >
          {{ view }}
        </button>
      </div>
      <span class="viewer-count">0 / 0</span>
    </div>
    <div class="viewer-body">
      <div class="viewer-placeholder">
        <span class="image-symbol"
          ><Image :size="34" :stroke-width="1.4" aria-hidden="true"
        /></span>
        <h2>{{ review ? '尚未选择复核影像' : '尚未选择影像' }}</h2>
        <p>
          {{ review ? '请从工作台选择影像和模型，再打开复核页面。' : '请先关联患者，再添加牙片。' }}
        </p>
        <PreviewAction v-if="!review" text="选择影像" primary /><span class="viewer-tip">{{
          review ? '提交复核后保留原始结果。' : 'PNG / JPEG · 单张最多 20 MiB · 每批最多 50 张'
        }}</span>
      </div>
    </div>
    <div class="viewer-bottom">
      <span>{{ title }}</span>
      <div class="viewer-tools">
        <button class="viewer-icon" type="button" disabled aria-label="缩小">
          <ZoomOut :size="17" aria-hidden="true" /></button
        ><span>适应容器</span
        ><button class="viewer-icon" type="button" disabled aria-label="放大">
          <ZoomIn :size="17" aria-hidden="true" /></button
        ><i /><button class="viewer-icon" type="button" disabled aria-label="展开查看">
          <Maximize :size="17" aria-hidden="true" />
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.viewer {
  overflow: clip;
  border: 1px solid var(--viewer-border);
  border-radius: var(--radius-lg);
  background: var(--viewer-bg);
  color: var(--viewer-text);
  min-width: 0;
}

.viewer-top,
.viewer-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  background: var(--viewer-chrome);
}

.viewer-top {
  min-height: 58px;
  border-bottom: 1px solid var(--viewer-border);
}

.viewer-tabs {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}

.viewer-tabs button {
  min-height: 44px;
  border: 0;
  background: transparent;
  color: var(--viewer-muted);
  border-radius: 6px;
  padding: 8px 12px;
  font-size: 14px;
}

.viewer-tabs button.selected {
  color: var(--viewer-text);
  background: var(--viewer-control);
}

.viewer-count,
.viewer-tip {
  color: var(--viewer-muted);
  font-size: 14px;
}

.viewer-body {
  min-height: 390px;
  display: grid;
  place-items: center;
  padding: 36px 20px;
}

.viewer-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  max-width: 380px;
  gap: 14px;
}

.image-symbol {
  display: inline-flex;
  color: var(--viewer-muted);
}

.viewer-placeholder h2 {
  font-size: 18px;
  color: var(--viewer-text);
  font-weight: 550;
}

.viewer-placeholder p {
  color: var(--viewer-muted);
  line-height: 1.8;
  font-size: 14px;
}

.viewer-tip {
  margin-top: 4px;
  line-height: 1.7;
}

.viewer-bottom {
  border-top: 1px solid var(--viewer-border);
  color: var(--viewer-muted);
  font-size: 14px;
}

.viewer-tools {
  display: flex;
  align-items: center;
  gap: 14px;
}

.viewer-icon {
  min-width: 44px;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  border: 0;
  padding: 3px;
  color: var(--viewer-muted);
  background: none;
  display: flex;
  opacity: 0.55;
}

.viewer-tools i {
  width: 1px;
  height: 16px;
  background: var(--viewer-border);
}

@media (width <= 760px) {
  .viewer-body {
    min-height: 330px;
  }

  .viewer-tabs button {
    padding: 7px 8px;
    font-size: 14px;
  }

  .viewer-top {
    padding: 9px 10px;
  }

  .viewer-count {
    display: none;
  }

  .viewer-bottom {
    padding: 12px;
  }

  .viewer-tools {
    gap: 10px;
  }
}
</style>
