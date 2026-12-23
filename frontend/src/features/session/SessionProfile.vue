<script setup lang="ts">
import { computed } from 'vue'
import { Eye, LogOut, Pencil } from '@lucide/vue'
import { useSessionStore } from './sessionStore'
const session = useSessionStore()
const label = computed(() =>
  session.state.connection !== 'ready'
    ? '待重新确认'
    : session.state.compatible !== true
      ? '版本待更新'
      : session.canWrite
        ? '可编辑'
        : '只读浏览',
)
async function logout() {
  try {
    await session.logout()
  } catch {
    /* Safe error shown by SessionPermissions. */
  }
}
</script>

<template>
  <div class="session-profile">
    <span class="session-mode" role="status">
      <Pencil v-if="session.canWrite" :size="16" aria-hidden="true" />
      <Eye v-else :size="16" aria-hidden="true" />
      {{ label }}
    </span>
    <button class="button" type="button" :disabled="session.state.pending !== null" @click="logout">
      <LogOut :size="16" aria-hidden="true" />退出
    </button>
  </div>
</template>

<style scoped>
.session-profile {
  display: flex;
  align-items: center;
  gap: var(--space-4);
}

.session-mode {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: 14px;
  color: var(--text-secondary);
}

.session-profile .button {
  border-color: transparent;
  padding-inline: var(--space-2);
}
</style>
