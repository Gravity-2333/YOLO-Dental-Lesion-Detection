<script setup lang="ts">
import { computed } from 'vue'
import type { ModelCatalog } from './detectionApi'
import type { DetectionOptions } from './detectionOptions'
const props = defineProps<{ catalog: ModelCatalog | null; compareEnabled?: boolean }>()
const options = defineModel<DetectionOptions>('options', { required: true })
const missingModels = computed(() => {
  const catalog = props.catalog
  return catalog
    ? options.value.model_ids.filter((id) => !catalog.items.some((model) => model.model_id === id))
    : []
})
</script>
<template>
  <div class="model-options">
    <label v-for="model in catalog?.items ?? []" :key="model.model_id">
      <input
        v-model="options.model_ids"
        type="checkbox"
        :value="model.model_id"
        :disabled="
          !options.model_ids.includes(model.model_id) &&
          (!model.available || (compareEnabled === false && options.model_ids.length >= 1))
        "
      />
      {{ model.display_name }}<span v-if="!model.available">（当前不可用）</span>
    </label>
    <label v-for="id in missingModels" :key="id"
      ><input v-model="options.model_ids" type="checkbox" :value="id" />已保存模型
      {{ id }}（未登记，请改选或在主机上检查）</label
    >
    <slot name="actions" />
    <p v-if="compareEnabled === false">对比模式已关闭。要换模型，请先取消当前选择。</p>
  </div>
  <details>
    <summary>检测参数</summary>
    <div class="parameter-row">
      <label
        >设备<select v-model="options.device">
          <option v-for="option in catalog?.device_options ?? []" :key="option" :value="option">
            {{ option }}
          </option>
        </select></label
      >
      <label
        >置信度阈值<input
          v-model.number="options.conf"
          type="number"
          min="0.01"
          max="0.99"
          step="any"
      /></label>
      <label
        >IoU 阈值<input v-model.number="options.iou" type="number" min="0.01" max="0.99" step="any"
      /></label>
      <label><input v-model="options.use_clahe" type="checkbox" />CLAHE 增强</label>
      <label><input v-model="options.auto_save" type="checkbox" />逐张自动保存病例</label>
    </div>
  </details>
</template>
<style scoped>
.model-options,
.parameter-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-4);
}

.model-options {
  gap: var(--space-2) var(--space-3);
}

.parameter-row {
  padding-block: var(--space-3);
}

.parameter-row label {
  display: grid;
  gap: var(--space-1);
  font-size: 14px;
}

.model-options label,
.parameter-row label:has(input[type='checkbox']) {
  display: flex;
  align-items: center;
  min-height: 44px;
  min-width: 0;
  gap: var(--space-2);
  font-size: 14px;
  overflow-wrap: anywhere;
}

input[type='checkbox'] {
  flex: none;
  margin: 0;
  width: 18px;
  height: 18px;
}

input:not([type='checkbox']),
select {
  min-height: 44px;
  padding: var(--space-2);
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-primary);
  border-radius: var(--radius-md);
  max-width: 100%;
  min-width: 0;
}

input[type='number'] {
  width: 110px;
}

summary {
  color: var(--accent);
  min-height: 44px;
  cursor: pointer;
  padding-block: var(--space-2);
}
</style>
