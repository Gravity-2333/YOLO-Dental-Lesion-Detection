<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { Stage, Layer, Group, Rect, Image as CanvasImage, Transformer } from 'vue-konva/core'
import 'konva/lib/shapes/Rect'
import 'konva/lib/shapes/Image'
import 'konva/lib/shapes/Transformer'
import type { Stage as StageNode } from 'konva/lib/Stage'
import { Rect as RectNode } from 'konva/lib/shapes/Rect'
import type { Transformer as TransformerNode } from 'konva/lib/shapes/Transformer'
import type { KonvaEventObject, Node } from 'konva/lib/Node'
import {
  panViewport,
  rectangleFromPoints,
  toDisplay,
  toImage,
  zoomAt,
  type Point,
} from './geometry'
import {
  readRectangle,
  rectangleAttributes,
  resetRectangle,
  transformerConfiguration,
} from './reviewCanvasAdapter'
import { useReviewViewport, type ReviewZoom } from './useReviewViewport'
import { useReviewTouchPan } from './useReviewTouchPan'
import type { FrozenBox, ImageSize, Rectangle, ReviewDocument } from './types'

const props = defineProps<{
  document: ReviewDocument
  image: HTMLImageElement
  size: ImageSize
  selected: string | null
  tool: 'select' | 'draw' | 'pan'
  editable: boolean
  initialZoom?: ReviewZoom | null
}>()
const emit = defineEmits<{
  select: [id: string | null]
  change: [id: string, rectangle: Rectangle]
  add: [rectangle: Rectangle]
  error: [message: string]
  capability: [geometry: boolean]
}>()
const host = ref<HTMLElement | null>(null)
const stage = shallowRef<{ getNode(): StageNode } | null>(null)
const transformer = shallowRef<{ getNode(): TransformerNode } | null>(null)
const { size, viewport, finePointer, fit, zoom, readingZoom } = useReviewViewport(
  host,
  () => props.size,
  props.initialZoom,
)
const imageMatches = computed(
  () =>
    props.image.naturalWidth === props.size.width &&
    props.image.naturalHeight === props.size.height,
)
const canEdit = computed(
  () => imageMatches.value && props.editable && finePointer.value && props.tool === 'select',
)
const draft = ref<Rectangle | null>(null)
const stroke = ref('#245edb')
const contrastStroke = ref('')
const excludedDash = computed(() => [6 / viewport.value.scale, 4 / viewport.value.scale])
let gesture: { start: Point; point: Point; pan: boolean } | null = null
let editing: { node: RectNode; box: FrozenBox; resize: boolean } | null = null
const selectedBox = computed(() => props.document.boxes.find((b) => b.box_id === props.selected))
const touchPan = useReviewTouchPan(
  host,
  viewport,
  () => imageMatches.value && props.tool === 'pan',
  cancel,
)
const groupConfig = computed(() => ({
  x: viewport.value.offsetX,
  y: viewport.value.offsetY,
  scaleX: viewport.value.scale,
  scaleY: viewport.value.scale,
}))
function rectConfig(box: FrozenBox) {
  return {
    ...rectangleAttributes(box.rectangle),
    id: box.box_id,
    name: 'review-box',
    stroke: stroke.value,
    strokeWidth: (box.box_id === props.selected && !canEdit.value ? 4 : 2) / viewport.value.scale,
    strokeEnabled: true,
    strokeScaleEnabled: true,
    fill: 'rgba(0,0,0,0)',
    dash: box.included ? [] : excludedDash.value,
    opacity: box.included ? 1 : 0.45,
    draggable: canEdit.value,
    preventDefault: false,
    dragDistance: 4,
  }
}
function attach() {
  const tr = transformer.value?.getNode()
  const node = stage.value
    ?.getNode()
    .findOne<RectNode>((node: Node) => node.name() === 'review-box' && node.id() === props.selected)
  tr?.nodes(canEdit.value && selectedBox.value && node ? [node] : [])
}
function focus() {
  const rectangle = selectedBox.value?.rectangle
  if (!rectangle) return
  cancel()
  viewport.value = {
    scale: viewport.value.scale,
    offsetX: size.value.width / 2 - ((rectangle.x1 + rectangle.x2) / 2) * viewport.value.scale,
    offsetY: size.value.height / 2 - ((rectangle.y1 + rectangle.y2) / 2) * viewport.value.scale,
  }
}
function reveal() {
  const rect = selectedBox.value?.rectangle
  if (!rect) return
  const topLeft = toDisplay({ x: rect.x1, y: rect.y1 }, viewport.value)
  const bottomRight = toDisplay({ x: rect.x2, y: rect.y2 }, viewport.value)
  if (
    topLeft.x < 0 ||
    topLeft.y < 0 ||
    bottomRight.x > size.value.width ||
    bottomRight.y > size.value.height
  )
    focus()
}
function selectBox(box: FrozenBox) {
  if (props.tool === 'select') emit('select', box.box_id)
}
function cancel() {
  const active = editing
  editing = null
  gesture = null
  draft.value = null
  if (active) {
    active.node.stopDrag()
    resetRectangle(active.node, active.box)
  }
  transformer.value?.getNode().stopTransform()
}
function begin(event: KonvaEventObject<MouseEvent>, box: FrozenBox, resize: boolean) {
  if (!canEdit.value || !(event.evt instanceof MouseEvent) || !(event.target instanceof RectNode)) {
    if (event.target instanceof RectNode) {
      event.target.stopDrag()
      resetRectangle(event.target, box)
    }
    cancel()
    return
  }
  editing = { node: event.target, box, resize }
}
function finish() {
  const active = editing
  editing = null
  if (!active) return
  try {
    const rectangle = readRectangle(active.node, active.box, props.size, active.resize)
    resetRectangle(active.node, active.box)
    if (canEdit.value) emit('change', active.box.box_id, rectangle)
  } catch {
    resetRectangle(active.node, active.box)
    emit('error', '框至少为2×2像素，且必须在图像内。')
  }
  void nextTick(attach)
}
function mouseDown(event: KonvaEventObject<MouseEvent>) {
  if (event.evt.button !== 0 || !finePointer.value) return
  const point = stage.value?.getNode().getPointerPosition()
  if (!point || editing) return
  const background =
    event.target === stage.value?.getNode() || event.target.name() === 'review-image'
  if (props.tool === 'pan' || (props.tool === 'draw' && props.editable)) {
    gesture = { start: point, point, pan: props.tool === 'pan' }
  } else if (background) emit('select', null)
}
function mouseMove() {
  const point = stage.value?.getNode().getPointerPosition()
  if (!gesture || !point) return
  if (gesture.pan) {
    viewport.value = panViewport(viewport.value, {
      x: point.x - gesture.point.x,
      y: point.y - gesture.point.y,
    })
    gesture.point = point
  } else {
    try {
      draft.value = rectangleFromPoints(
        toImage(gesture.start, viewport.value),
        toImage(point, viewport.value),
        props.size,
      )
    } catch {
      draft.value = null
    }
  }
}
function mouseUp() {
  if (!gesture) return
  const active = gesture,
    rectangle = draft.value
  const point = stage.value?.getNode().getPointerPosition()
  gesture = null
  draft.value = null
  if (
    active &&
    !active.pan &&
    rectangle &&
    point &&
    props.editable &&
    finePointer.value &&
    Math.hypot(point.x - active.start.x, point.y - active.start.y) >= 4
  )
    emit('add', rectangle)
}
function wheel(event: KonvaEventObject<WheelEvent>) {
  if (!event.evt.ctrlKey || !finePointer.value) return
  event.evt.preventDefault()
  cancel()
  const anchor = stage.value?.getNode().getPointerPosition()
  if (anchor)
    viewport.value = zoomAt(
      viewport.value,
      Math.max(0.05, Math.min(8, viewport.value.scale * (event.evt.deltaY > 0 ? 1 / 1.1 : 1.1))),
      anchor,
    )
}
watch(
  () => [
    props.document,
    props.image,
    props.selected,
    props.editable,
    props.tool,
    finePointer.value,
  ],
  () => {
    touchPan.cancel()
    cancel()
    void nextTick(attach)
  },
)
watch(size, () => {
  touchPan.cancel()
  cancel()
  void nextTick(attach)
})
watch(finePointer, (value) => emit('capability', value), { immediate: true })
onMounted(() => {
  if (host.value) {
    const style = getComputedStyle(host.value)
    stroke.value = style.getPropertyValue('--accent').trim()
    contrastStroke.value = style.getPropertyValue('--viewer-text').trim()
  }
  void nextTick(attach)
  window.addEventListener('blur', cancel)
  window.addEventListener('mouseup', mouseUp)
})
onBeforeUnmount(() => {
  cancel()
  transformer.value?.getNode().nodes([])
  window.removeEventListener('blur', cancel)
  window.removeEventListener('mouseup', mouseUp)
})
defineExpose({ fit, zoom, focus, reveal, readingZoom })
</script>

<template>
  <div
    ref="host"
    class="review-canvas"
    :class="{ 'review-canvas-touch-pan': tool === 'pan' }"
    aria-label="复核画布"
    :data-scale="viewport.scale"
    :data-offset-x="viewport.offsetX"
    :data-offset-y="viewport.offsetY"
  >
    <p v-if="!imageMatches" role="alert">影像尺寸与原始结果不符，不能编辑。</p>
    <Stage
      v-if="imageMatches"
      ref="stage"
      :config="{ ...size, preventDefault: false }"
      @mousedown="mouseDown"
      @mousemove="mouseMove"
      @mouseup="mouseUp"
      @mouseleave="cancel"
      @wheel="wheel"
    >
      <Layer>
        <Group :config="groupConfig">
          <CanvasImage
            :config="{
              image,
              width: props.size.width,
              height: props.size.height,
              name: 'review-image',
              preventDefault: false,
            }"
          />
          <Rect
            v-for="box in document.boxes"
            :key="box.box_id"
            :config="rectConfig(box)"
            @mousedown="selectBox(box)"
            @click="selectBox(box)"
            @tap="selectBox(box)"
            @dragstart="begin($event, box, false)"
            @dragend="finish"
            @transformstart="begin($event, box, true)"
            @transformend="finish"
          />
          <Rect
            v-if="selectedBox && !canEdit && contrastStroke"
            :config="{
              ...rectangleAttributes(selectedBox.rectangle),
              stroke: contrastStroke,
              strokeWidth: 1 / viewport.scale,
              dash: selectedBox.included ? [] : excludedDash,
              listening: false,
            }"
          />
          <Rect
            v-if="draft"
            :config="{
              ...rectangleAttributes(draft),
              stroke: '#fff',
              strokeWidth: 1 / viewport.scale,
              listening: false,
            }"
          />
          <Transformer ref="transformer" :config="transformerConfiguration(viewport.scale)" />
        </Group>
      </Layer>
    </Stage>
  </div>
</template>

<style scoped>
.review-canvas {
  width: 100%;
  height: min(60vh, 560px);
  min-height: 280px;
  background: var(--viewer-bg);
  overflow: hidden;
}

.review-canvas-touch-pan {
  touch-action: none;
}
</style>
