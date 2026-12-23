<script setup lang="ts">
import { ClipboardList, Layers, ListOrdered, Play, SlidersHorizontal, Upload } from '@lucide/vue'
import PreviewAction from '@/shared/ui/PreviewAction.vue'
import ViewerFrame from '@/shared/ui/ViewerFrame.vue'
</script>

<template>
  <div class="page-heading">
    <h1>检测工作台</h1>
    <div class="heading-actions">
      <PreviewAction text="检测参数">
        <SlidersHorizontal :size="16" aria-hidden="true" /> </PreviewAction
      ><PreviewAction text="添加影像" primary>
        <Upload :size="16" aria-hidden="true" />
      </PreviewAction>
    </div>
  </div>
  <section class="context-bar panel" aria-label="本次检测配置">
    <div class="context-item"><span>当前患者</span><strong>未关联患者</strong></div>
    <div class="context-item"><span>检测模型</span><strong>预览未加载模型</strong></div>
    <div class="context-item"><span>保存方式</span><strong>手动保存</strong></div>
    <button class="button button-primary" type="button" disabled>
      <Play :size="16" aria-hidden="true" />开始检测
    </button>
  </section>
  <div class="workbench-grid">
    <ViewerFrame />
    <section class="panel results-panel" aria-labelledby="results-heading">
      <div class="panel-heading">
        <h2 id="results-heading">检测结果</h2>
        <span class="status-badge">尚未检测</span>
      </div>
      <div class="empty-state">
        <span class="empty-icon"><ClipboardList :size="25" aria-hidden="true" /></span>
        <h3>暂无检测结果</h3>
        <p>检测完成后可核对类别、位置和模型分数。</p>
      </div>
      <div class="results-note">
        <Layers :size="17" aria-hidden="true" />
        <p>两个模型的原始结果分别保留，不会合并。</p>
      </div>
      <div class="result-actions">
        <button class="button" type="button" disabled>进入复核</button
        ><button class="button" type="button" disabled>保存病例</button>
      </div>
    </section>
  </div>
  <section class="panel queue-panel" aria-label="批量影像队列">
    <div class="panel-heading">
      <h2>
        <ListOrdered :size="18" aria-hidden="true" /> 影像队列 <span class="muted">0 张</span>
      </h2>
      <span class="muted">按添加顺序处理</span>
    </div>
    <p class="queue-empty">尚未添加影像。</p>
  </section>
</template>

<style scoped>
.context-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-6);
  padding: var(--space-4) var(--space-5);
  margin-bottom: var(--space-5);
}

.context-item {
  display: grid;
  gap: var(--space-1);
  flex: 1;
  min-width: 145px;
}

.context-item span {
  font-size: 14px;
  color: var(--text-muted);
}

.context-item strong {
  font-weight: 550;
  font-size: 14px;
}

.workbench-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 290px;
  gap: var(--space-5);
  align-items: stretch;
}

.results-panel {
  display: flex;
  flex-direction: column;
}

.results-panel .empty-state {
  flex: 1;
  padding-inline: var(--space-5);
}

.results-note {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-4);
  margin: 0 var(--space-4);
  border-radius: var(--radius-md);
  background: var(--surface-muted);
  color: var(--text-secondary);
  font-size: 14px;
}

.results-note svg {
  flex: none;
  margin-top: var(--space-1);
}

.result-actions {
  display: flex;
  gap: var(--space-2);
  padding: var(--space-4);
}

.result-actions .button {
  flex: 1;
}

.queue-panel {
  margin-top: var(--space-5);
}

.queue-panel h2 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.queue-empty {
  padding: var(--space-6);
  color: var(--text-secondary);
  font-size: 14px;
}

@media (width <= 1180px) {
  .workbench-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .results-panel .empty-state {
    padding-block: var(--space-6);
  }
}

@media (width <= 760px) {
  .context-bar {
    gap: var(--space-4);
  }

  .context-bar > .button {
    width: 100%;
  }

  .queue-panel .panel-heading {
    flex-wrap: wrap;
  }
}
</style>
