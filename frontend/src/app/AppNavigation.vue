<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { navigation } from './navigation'

defineEmits<{ navigate: [] }>()
</script>

<template>
  <nav aria-label="工作区导航" class="navigation">
    <RouterLink
      v-for="item in navigation"
      :key="item.path"
      :to="item.path"
      class="navigation-link"
      active-class="is-active"
      @click="$emit('navigate')"
    >
      <component :is="item.icon" :size="20" aria-hidden="true" />
      <span>{{ item.title }}</span>
    </RouterLink>
  </nav>
</template>

<style scoped>
.navigation {
  display: grid;
  gap: 6px;
}

.navigation-link {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 46px;
  padding: 10px 14px;
  color: var(--nav-label, var(--text-secondary));
  font-weight: 500;
}

.navigation-link:hover {
  background: var(--nav-hover, var(--surface-muted));
  color: var(--nav-current, var(--text-primary));
}

.navigation-link.is-active {
  color: var(--nav-current, var(--accent));
  background: var(--nav-bg, var(--accent-soft));
  box-shadow: inset 3px 0 currentcolor;
  font-weight: 600;
}

.navigation-link:focus-visible {
  outline-color: var(--nav-current, var(--accent));
}
</style>
