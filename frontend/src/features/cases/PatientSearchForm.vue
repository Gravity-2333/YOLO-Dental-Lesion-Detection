<script setup lang="ts">
import { Search, X } from '@lucide/vue'
import { ref, useId } from 'vue'
const fieldId = useId()
const field = ref<HTMLInputElement | null>(null)
const input = defineModel<string>({ required: true })
defineProps<{ editing: boolean; disabled?: boolean }>()
const emit = defineEmits<{ search: [term: string] }>()
function clear() {
  input.value = ''
  field.value?.focus()
}
</script>
<template>
  <form
    class="patient-search"
    role="search"
    aria-label="查找患者"
    @submit.prevent="emit('search', input.trim())"
  >
    <div class="search-entry">
      <label :for="fieldId">查找患者</label>
      <input
        :id="fieldId"
        ref="field"
        v-model="input"
        type="search"
        placeholder="姓名、外部编号或档案 ID"
        maxlength="200"
        :disabled="disabled"
        :aria-describedby="editing ? fieldId + '-hint' : undefined"
      />
      <button
        v-if="input"
        class="clear-search"
        type="button"
        title="清除查找"
        :disabled="disabled"
        @click="clear"
      >
        <X :size="17" aria-hidden="true" />
        <span class="sr-only">清除查找</span>
      </button>
    </div>
    <button class="button" type="submit" :disabled="disabled">
      <Search :size="16" aria-hidden="true" />查找
    </button>
    <span v-if="editing" :id="fieldId + '-hint'" class="search-hint muted" role="status">
      按回车或点「查找」查看匹配的患者。
    </span>
  </form>
</template>
<style scoped>
.patient-search {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: end;
}

.search-entry {
  position: relative;
  display: grid;
  flex: 1 1 14rem;
  min-width: 0;
  gap: var(--space-1);
  font-size: 14px;
}

.patient-search input {
  width: 100%;
  min-width: 0;
  min-height: 44px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text-primary);
  font: inherit;
}

.patient-search input:not(:placeholder-shown) {
  padding-right: 44px;
}

.patient-search input::-webkit-search-cancel-button {
  appearance: none;
}

.clear-search {
  position: absolute;
  right: 0;
  bottom: 0;
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}

.clear-search:hover {
  background: var(--accent-soft);
  color: var(--accent);
}

.search-hint {
  flex-basis: 100%;
}

@media (width <= 480px) {
  .search-entry {
    flex-basis: 11rem;
  }

  .patient-search input {
    padding-inline: var(--space-2);
  }

  .patient-search .button {
    padding-inline: var(--space-3);
  }

  .patient-search .button svg {
    display: none;
  }
}
</style>
