<script setup lang="ts">
import { CheckCheck, History, MousePointer2, Redo2, SquareDashed, Undo2 } from '@lucide/vue'
import { RouterLink } from 'vue-router'
import ViewerFrame from '@/shared/ui/ViewerFrame.vue'
import { defineAsyncComponent, ref } from 'vue'
const showPrototype = ref(false)
const layoutPreview = __APP_MODE__ === 'layout-preview'
const ReviewCanvasPrototype = defineAsyncComponent(
  () => import('@/features/review/ReviewCanvasPrototype.vue'),
)
</script>

<template>
  <div class="page-heading">
    <h1>结果复核</h1>
    <div class="heading-actions">
      <button class="button" type="button" disabled>放弃草稿</button
      ><button class="button button-primary" type="button" disabled>
        <CheckCheck :size="17" aria-hidden="true" />保存复核
      </button>
    </div>
  </div>
  <div class="review-grid">
    <div>
      <section class="panel review-toolbar" aria-label="框编辑工具">
        <div class="button-row">
          <button class="icon-button" type="button" disabled aria-label="选择检测框">
            <MousePointer2 :size="18" aria-hidden="true" /></button
          ><button class="icon-button" type="button" disabled aria-label="新增矩形框">
            <SquareDashed :size="18" aria-hidden="true" /></button
          ><span class="tool-divider" /><button
            class="icon-button"
            type="button"
            disabled
            aria-label="撤销"
          >
            <Undo2 :size="18" aria-hidden="true" /></button
          ><button class="icon-button" type="button" disabled aria-label="重做">
            <Redo2 :size="18" aria-hidden="true" />
          </button>
        </div>
        <span class="muted">尚未打开病例</span>
      </section>
      <ViewerFrame title="复核画布" review />
      <p class="review-hint">
        电脑可编辑矩形框。手机和平板可浏览影像、确认或排除检测框、修改类别。
      </p>
      <template v-if="layoutPreview">
        <button class="button" @click="showPrototype = !showPrototype">
          {{ showPrototype ? '关闭合成画布原型' : '打开合成画布原型' }}
        </button>
        <ReviewCanvasPrototype v-if="showPrototype" />
      </template>
    </div>
    <aside class="panel">
      <div class="panel-heading">
        <h2>复核明细</h2>
        <span class="status-badge">未选择</span>
      </div>
      <div class="empty-state">
        <span class="empty-icon"><History :size="25" aria-hidden="true" /></span>
        <h3>先选择一份检测结果</h3>
        <p>选择影像和模型后，可逐个核对检测框。</p>
        <RouterLink class="button" to="/cases"> 打开病例档案 </RouterLink>
      </div>
      <div class="revision-note">
        <strong>草稿和正式版本</strong>
        <p>草稿可继续编辑。提交复核后才会生成正式版本。导出报告时可选择版本。</p>
      </div>
    </aside>
  </div>
</template>

<style scoped>
.review-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 290px;
  gap: var(--space-5);
  align-items: start;
}

.review-toolbar {
  padding: var(--space-3);
  margin-bottom: var(--space-3);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
}

.tool-divider {
  height: 24px;
  width: 1px;
  background: var(--border);
  margin-inline: var(--space-1);
}

.review-hint {
  margin-top: var(--space-3);
  color: var(--text-secondary);
  font-size: 14px;
}

.revision-note {
  padding: var(--space-5);
  border-top: 1px solid var(--border);
  font-size: 14px;
  color: var(--text-secondary);
}

.revision-note strong {
  color: var(--text-primary);
  font-weight: 550;
}

.revision-note p {
  margin-top: var(--space-2);
}

@media (width <= 1180px) {
  .review-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (pointer: coarse) {
  .review-toolbar .button-row {
    display: none;
  }
}
</style>
