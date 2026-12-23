<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import ReviewCanvas from './ReviewCanvas.vue'
import { createReviewEditor } from './reviewCommands'
import { prototypeImage, prototypeResult } from './prototypeFixture'
import type { Category, FrozenBox, Rectangle } from './types'

const raw = prototypeResult(),
  editor = createReviewEditor(raw)
const document = shallowRef(editor.snapshot())
const history = ref(editor.history())
const image = shallowRef<HTMLImageElement | null>(null)
const canvas = shallowRef<InstanceType<typeof ReviewCanvas> | null>(null)
const selected = ref<string | null>('top-left')
const tool = ref<'select' | 'draw' | 'pan'>('select')
const editable = ref(true),
  error = ref(''),
  ready = ref(false)
const geometryAvailable = ref(false)
const active = computed(() => document.value.boxes.find((box) => box.box_id === selected.value))
let disposed = false
function refresh() {
  document.value = editor.snapshot()
  history.value = editor.history()
}
function command(action: () => unknown) {
  error.value = ''
  try {
    action()
    refresh()
  } catch {
    error.value = '操作未生效，请检查矩形至少2×2像素且在图像内。'
  }
}
function change(id: string, rectangle: Rectangle) {
  command(() => editor.setRectangle(id, rectangle))
}
function add(rectangle: Rectangle) {
  command(() => editor.addManual('Caries', rectangle))
}
function selectedCommand(action: (box: FrozenBox) => unknown) {
  const box = active.value
  if (box && editable.value) command(() => action(box))
}
function restoreAll() {
  if (editable.value && window.confirm('恢复全部原始框并移除人工框？此操作可撤销。'))
    command(() => editor.restoreAll(true))
}
function category(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  const id = selected.value
  if (
    id &&
    editable.value &&
    (value === 'Caries' || value === 'Periapical_Lesion' || value === 'Impacted')
  ) {
    const next: Category = value
    command(() => editor.setCategory(id, next))
  }
}
async function load() {
  error.value = ''
  try {
    const result = await prototypeImage()
    if (!disposed) {
      image.value = result
      ready.value = true
    }
  } catch {
    if (!disposed) error.value = '合成图加载失败，可重试。'
  }
}
onMounted(load)
onBeforeUnmount(() => {
  disposed = true
  image.value = null
})
</script>

<template>
  <section class="panel prototype" aria-label="合成复核画布原型">
    <div class="prototype-heading">
      <h2>合成坐标图原型</h2>
      <span class="status-badge">不连接病例保存</span>
    </div>
    <p class="muted">1600×800刻度图，四角各一个原始框。电脑鼠标可改框，触摸不启动几何编辑。</p>
    <div class="button-row" aria-label="原型工具">
      <label
        >工具
        <select v-model="tool" aria-label="原型工具模式">
          <option value="select">选择/移动</option>
          <option v-if="geometryAvailable" value="draw">新增框</option>
          <option value="pan">平移画面</option>
        </select></label
      >
      <label><input v-model="editable" type="checkbox" />允许编辑</label>
      <button class="button" @click="canvas?.fit()">适应窗口</button>
      <button class="button" :disabled="!active" @click="canvas?.focus()">定位此框</button>
      <button
        v-for="scale in [0.25, 1, 4]"
        :key="scale"
        class="button"
        @click="canvas?.zoom(scale)"
      >
        {{ scale }}倍
      </button>
      <button class="button" :disabled="!editable || !history.undo" @click="command(editor.undo)">
        撤销
      </button>
      <button class="button" :disabled="!editable || !history.redo" @click="command(editor.redo)">
        重做
      </button>
      <button class="button" :disabled="!editable" @click="command(editor.confirmAll)">
        全部确认
      </button>
      <button class="button" :disabled="!editable" @click="restoreAll">整份恢复原始</button>
    </div>
    <p v-if="error" role="alert">
      {{ error }} <button v-if="!ready" class="button" @click="load">重试</button>
    </p>
    <ReviewCanvas
      v-if="image"
      ref="canvas"
      :document="document"
      :image="image"
      :size="raw"
      :selected="selected"
      :tool="tool"
      :editable="editable"
      @select="selected = $event"
      @change="change"
      @add="add"
      @error="error = $event"
      @capability="geometryAvailable = $event"
    />
    <div v-else role="status">正在准备合成刻度图…</div>
    <div class="prototype-details">
      <label
        >当前框
        <select v-model="selected" aria-label="当前框">
          <option :value="null">未选择</option>
          <option v-for="box in document.boxes" :key="box.box_id" :value="box.box_id">
            {{ box.box_id }}
          </option>
        </select></label
      >
      <template v-if="active">
        <label
          >类别
          <select :value="active.category" :disabled="!editable" @change="category">
            <option>Caries</option>
            <option>Periapical_Lesion</option>
            <option>Impacted</option>
          </select></label
        >
        <button
          class="button"
          :disabled="!editable"
          @click="selectedCommand((box) => editor.confirmBox(box.box_id))"
        >
          确认此框
        </button>
        <button
          class="button"
          :disabled="!editable"
          @click="selectedCommand((box) => editor.setIncluded(box.box_id, !box.included))"
        >
          {{ active.included ? '排除此框' : '恢复保留' }}
        </button>
        <button
          class="button"
          :disabled="!editable"
          @click="selectedCommand((box) => editor.restoreBox(box.box_id))"
        >
          恢复此框原始
        </button>
      </template>
    </div>
    <output aria-label="原型规范坐标" class="prototype-output">{{
      JSON.stringify({
        boxes: document.boxes,
        history,
        rawUnchanged: JSON.stringify(raw) === JSON.stringify(prototypeResult()),
      })
    }}</output>
  </section>
</template>

<style scoped>
.prototype {
  padding: var(--space-5);
  margin-top: var(--space-5);
}

.prototype-heading,
.prototype-details {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}

.button-row,
.prototype-details {
  margin-block: var(--space-3);
}

.prototype-output {
  display: block;
  max-height: 180px;
  overflow: auto;
  font: 12px monospace;
  overflow-wrap: anywhere;
  color: var(--text-secondary);
}

select {
  max-width: 100%;
}
</style>
