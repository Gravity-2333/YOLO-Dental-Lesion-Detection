<script setup lang="ts">
import { CircleAlert } from '@lucide/vue'
function reload() {
  window.location.reload()
}
</script>

<template>
  <main class="app-failure">
    <section class="panel empty-state" role="alert">
      <span class="empty-icon"><CircleAlert :size="26" aria-hidden="true" /></span>
      <h1>界面暂时无法继续显示</h1>
      <p>已经提交的后台任务不会因页面关闭而自动取消。请重新加载后查询状态。</p>
      <button class="button button-primary" type="button" @click="reload">重新加载页面</button>
    </section>
  </main>
</template>

<style scoped>
.app-failure {
  min-height: 100dvh;
  display: grid;
  place-items: center;
  padding: var(--space-6);
}

.app-failure section {
  max-width: 500px;
}

.app-failure h1 {
  font-size: 24px;
}
</style>
