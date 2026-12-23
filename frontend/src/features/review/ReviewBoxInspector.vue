<script setup lang="ts">
import { Check, CircleMinus, CirclePlus, RotateCcw, Trash2 } from '@lucide/vue'
import { onMounted, useTemplateRef, watch } from 'vue'
import type { Category, FrozenBox, ReviewDocument } from './types'
const props = defineProps<{
  document: ReviewDocument
  selected: string | null
  editable: boolean
  confidence: (box: FrozenBox) => number | null
}>()
const emit = defineEmits<{
  select: [id: string]
  category: [id: string, value: Category]
  confirm: [id: string]
  include: [id: string, value: boolean]
  restore: [id: string]
}>()
function category(id: string, event: Event) {
  const value = (event.target as HTMLSelectElement).value
  if (value === 'Caries' || value === 'Periapical_Lesion' || value === 'Impacted')
    emit('category', id, value)
}
const list = useTemplateRef<HTMLOListElement>('list')
function revealSelection() {
  const container = list.value
  const row = container?.querySelector('li.selected')
  if (!container || !row) return
  const bounds = container.getBoundingClientRect()
  const item = row.getBoundingClientRect()
  // Only scroll the nested list so the canvas and toolbar stay in place.
  if (item.top < bounds.top || item.height > bounds.height)
    container.scrollTop += item.top - bounds.top
  else if (item.bottom > bounds.bottom) container.scrollTop += item.bottom - bounds.bottom
}
onMounted(revealSelection)
watch([() => props.selected, () => props.document.boxes.length], revealSelection, { flush: 'post' })
</script>
<template>
  <aside class="panel review-inspector" aria-label="复核明细">
    <div class="panel-heading">
      <h2>复核明细</h2>
      <span class="status-badge">{{ document.boxes.length }} 个框</span>
    </div>
    <p v-if="!document.boxes.length" class="muted">当前没有检测框，可在电脑上新增矩形框。</p>
    <ol ref="list" class="box-list">
      <li
        v-for="(box, index) in document.boxes"
        :key="box.box_id"
        :class="{ selected: selected === box.box_id }"
      >
        <button
          class="button"
          :aria-pressed="selected === box.box_id"
          @click="emit('select', box.box_id)"
        >
          病灶 {{ index + 1 }} · {{ box.category }}
        </button>
        <span
          >{{ box.confirmed ? '已确认' : '待确认' }} · {{ box.included ? '保留' : '已排除' }}</span
        >
        <span class="muted">{{
          box.source === 'manual'
            ? '人工新增，无模型分数'
            : `原模型分数 ${confidence(box)?.toFixed(3) ?? '不可用'}`
        }}</span>
        <template v-if="selected === box.box_id">
          <label
            >类别<select
              :value="box.category"
              :disabled="!editable"
              @change="category(box.box_id, $event)"
            >
              <option>Caries</option>
              <option>Periapical_Lesion</option>
              <option>Impacted</option>
            </select></label
          >
          <div class="button-row">
            <button class="button" :disabled="!editable" @click="emit('confirm', box.box_id)">
              <Check :size="16" aria-hidden="true" />
              确认此框
            </button>
            <button
              class="button"
              :disabled="!editable"
              @click="emit('include', box.box_id, !box.included)"
            >
              <component
                :is="box.included ? CircleMinus : CirclePlus"
                :size="16"
                aria-hidden="true"
              />
              {{ box.included ? '排除此框' : '恢复保留' }}
            </button>
            <button class="button" :disabled="!editable" @click="emit('restore', box.box_id)">
              <component
                :is="box.source === 'manual' ? Trash2 : RotateCcw"
                :size="16"
                aria-hidden="true"
              />
              {{ box.source === 'manual' ? '移除人工框' : '恢复此框原始' }}
            </button>
          </div>
        </template>
      </li>
    </ol>
  </aside>
</template>
<style scoped>
.box-list {
  list-style: none;
  padding: var(--space-3);
  display: grid;
  gap: var(--space-3);
  max-height: 65vh;
  overflow: auto;
}

.box-list li {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  overflow-wrap: anywhere;
}

.box-list .selected {
  border-color: var(--accent);
  background: var(--accent-soft);
}

label {
  display: grid;
  gap: var(--space-1);
}

select {
  min-height: 44px;
  background: var(--surface);
  color: var(--text-primary);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}
</style>
