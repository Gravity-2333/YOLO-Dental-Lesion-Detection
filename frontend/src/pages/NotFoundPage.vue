<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { MapPinOff } from '@lucide/vue'
</script>

<template>
  <section class="panel empty-state">
    <span class="empty-icon"><MapPinOff :size="26" aria-hidden="true" /></span>
    <h1>找不到这个页面</h1>
    <p>页面地址可能已更改，可以从导航进入工作区。</p>
    <RouterLink class="button button-primary" to="/workbench"> 返回检测工作台 </RouterLink>
  </section>
</template>
