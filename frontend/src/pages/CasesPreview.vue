<script setup lang="ts">
import { FolderOpen, Plus, Search } from '@lucide/vue'
import { RouterLink } from 'vue-router'
</script>

<template>
  <div class="page-heading">
    <h1>病例档案</h1>
    <RouterLink class="button button-primary" to="/workbench">
      <Plus :size="17" aria-hidden="true" />新建检测
    </RouterLink>
  </div>
  <section class="panel" aria-labelledby="case-list-heading">
    <div class="case-toolbar">
      <h2 id="case-list-heading">全部病例 <span class="muted">0</span></h2>
      <div class="case-filters">
        <label class="search-field"
          ><Search :size="18" aria-hidden="true" /><input
            class="search-input"
            type="search"
            placeholder="搜索患者或病例"
            disabled
            aria-label="搜索患者或病例，预览时无法搜索" /></label
        ><label class="field"
          ><span class="sr-only">复核状态</span
          ><select disabled>
            <option>全部复核状态</option>
          </select></label
        >
      </div>
    </div>
    <div class="list-columns" aria-hidden="true">
      <span>病例 / 患者</span><span>检测模型</span><span>复核状态</span><span>保存时间</span>
    </div>
    <div class="empty-state case-empty">
      <span class="empty-icon"><FolderOpen :size="27" aria-hidden="true" /></span>
      <h3>暂无病例</h3>
      <p>检测后可手动保存病例，也可以打开自动保存。已保存的病例无需重新检测。</p>
      <RouterLink class="button" to="/workbench"> 前往检测工作台 </RouterLink>
    </div>
    <div class="list-footer"><span>预览模式</span><span>共 0 条</span></div>
  </section>
</template>

<style scoped>
.case-toolbar {
  padding: var(--space-5);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-4);
}

.case-toolbar h2 {
  font-size: 16px;
}

.case-toolbar h2 span {
  margin-left: var(--space-2);
}

.case-filters {
  display: flex;
  gap: var(--space-3);
}

.search-field {
  position: relative;
  display: flex;
  align-items: center;
}

.search-field svg {
  position: absolute;
  left: var(--space-3);
  color: var(--text-muted);
}

.search-input {
  padding-left: 38px;
  max-width: 270px;
  font-size: 14px;
}

.list-columns {
  display: grid;
  grid-template-columns: 2fr 1.4fr 1fr 1fr;
  padding: var(--space-3) var(--space-5);
  background: var(--surface-muted);
  border-block: 1px solid var(--border);
  font-size: 14px;
  color: var(--text-secondary);
}

.case-empty {
  min-height: 360px;
}

.list-footer {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
  border-top: 1px solid var(--border);
  font-size: 14px;
  color: var(--text-muted);
}

@media (width <= 760px) {
  .case-filters {
    flex-direction: column;
    width: 100%;
  }

  .search-input {
    max-width: none;
  }

  .list-columns {
    display: none;
  }

  .case-empty {
    min-height: 300px;
  }

  .list-footer {
    flex-wrap: wrap;
  }
}
</style>
