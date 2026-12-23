<script setup lang="ts">
import { ref, watch } from 'vue'
import {
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Focus,
  Hand,
  MousePointer2,
  Redo2,
  RotateCcw,
  Scan,
  SquareDashed,
  Undo2,
} from '@lucide/vue'
import type { ReviewContext } from './reviewContextApi'
const props = defineProps<{
  models: ReviewContext['models']
  modelId: string
  tool: 'select' | 'draw' | 'pan'
  geometry: boolean
  editable: boolean
  locked: boolean
  selectedIndex: number
  boxCount: number
  pendingCount: number
  undo: number
  redo: number
}>()
const emit = defineEmits<{
  model: [id: string]
  tool: [value: 'select' | 'draw' | 'pan']
  zoom: [scale: number]
  fit: []
  focus: []
  navigate: [offset: number, pendingOnly?: boolean]
  undo: []
  redo: []
  confirmAll: []
  restoreAll: []
}>()
const displayModel = ref(props.modelId)
watch(
  () => props.modelId,
  (value) => {
    displayModel.value = value
  },
)

function changeModel() {
  const next = displayModel.value
  displayModel.value = props.modelId
  emit('model', next)
}
</script>
<template>
  <section class="panel review-toolbar" aria-label="复核工具">
    <div class="toolbar-heading">
      <label class="model-picker"
        >复核模型
        <select v-model="displayModel" :disabled="locked" @change="changeModel">
          <option v-for="entry in models" :key="entry.model_id" :value="entry.model_id">
            {{ entry.model_id }}
          </option>
        </select>
      </label>
      <button class="button confirm-all" :disabled="!editable" @click="emit('confirmAll')">
        <CheckCheck :size="16" aria-hidden="true" />全部确认
      </button>
    </div>
    <div class="toolbar-line">
      <div class="tool-group tool-modes" role="group" aria-label="画布工具">
        <button class="button" :aria-pressed="tool === 'select'" @click="emit('tool', 'select')">
          <MousePointer2 :size="16" aria-hidden="true" />{{
            geometry && editable ? '选择/移动' : '选择病灶'
          }}
        </button>
        <button
          v-if="geometry && editable"
          class="button"
          :aria-pressed="tool === 'draw'"
          @click="emit('tool', 'draw')"
        >
          <SquareDashed :size="16" aria-hidden="true" />新增矩形
        </button>
        <button class="button" :aria-pressed="tool === 'pan'" @click="emit('tool', 'pan')">
          <Hand :size="16" aria-hidden="true" />平移
        </button>
      </div>
      <div class="tool-group history-tools" role="group" aria-label="编辑历史">
        <button class="button" :disabled="!editable || !undo" @click="emit('undo')">
          <Undo2 :size="16" aria-hidden="true" />撤销
        </button>
        <button class="button" :disabled="!editable || !redo" @click="emit('redo')">
          <Redo2 :size="16" aria-hidden="true" />重做
        </button>
      </div>
    </div>
    <div class="toolbar-line toolbar-view">
      <div class="tool-group" role="group" aria-label="影像缩放">
        <button class="button" aria-label="适应窗口" @click="emit('fit')">
          <Scan :size="16" aria-hidden="true" />适应
        </button>
        <button
          v-for="scale in [0.25, 1, 4]"
          :key="scale"
          class="button"
          :aria-label="`${scale}倍`"
          @click="emit('zoom', scale)"
        >
          {{ scale * 100 }}%
        </button>
      </div>
      <div class="tool-group lesion-tools" role="group" aria-label="病灶导航">
        <button
          class="button"
          :disabled="!boxCount"
          aria-label="上一病灶"
          title="上一病灶"
          @click="emit('navigate', -1)"
        >
          <ChevronLeft :size="16" aria-hidden="true" />
        </button>
        <button
          class="button"
          :disabled="selectedIndex < 0"
          aria-label="定位此框"
          :aria-description="
            selectedIndex >= 0 ? `病灶 ${selectedIndex + 1}，共 ${boxCount} 个` : undefined
          "
          @click="emit('focus')"
        >
          <Focus :size="16" aria-hidden="true" />定位此框
          <span v-if="selectedIndex >= 0" class="lesion-position"
            >{{ selectedIndex + 1 }}/{{ boxCount }}</span
          >
        </button>
        <button
          class="button"
          :disabled="!boxCount"
          aria-label="下一病灶"
          title="下一病灶"
          @click="emit('navigate', 1)"
        >
          <ChevronRight :size="16" aria-hidden="true" />
        </button>
      </div>
      <button
        v-if="boxCount"
        class="button"
        :disabled="!pendingCount"
        @click="emit('navigate', 1, true)"
      >
        {{ pendingCount ? `下一待确认（${pendingCount}）` : '待确认 0 个' }}
      </button>
      <details class="restore-tools">
        <summary>重置操作</summary>
        <button class="button" :disabled="!editable" @click="emit('restoreAll')">
          <RotateCcw :size="16" aria-hidden="true" />
          恢复全部原始
        </button>
      </details>
    </div>
    <p v-if="!geometry" class="muted">
      选择“平移”后可单指拖动、双指缩放影像；切回“选择病灶”可点击框或滚动页面。
    </p>
  </section>
</template>
<style scoped src="./reviewToolbar.css"></style>
