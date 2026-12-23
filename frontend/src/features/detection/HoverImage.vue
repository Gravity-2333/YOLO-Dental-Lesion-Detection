<script setup lang="ts">
import { onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { magnifierSample } from './magnifierGeometry'
import { paintMagnifier } from './magnifierCanvas'

const props = defineProps<{
  src: string
  alt: string
  scale: number
  enabled: boolean
  magnification: number
}>()
const emit = defineEmits<{ failure: []; magnification: [value: number] }>()
const image = ref<HTMLImageElement | null>(null)
const canvas = ref<HTMLCanvasElement | null>(null)
const visible = ref(false)
const placement = shallowRef({ left: 8, top: 8, width: 224, height: 144 })
let frame: number | null = null
let cursor: { x: number; y: number } | null = null
function hide() {
  visible.value = false
  cursor = null
  if (frame !== null) cancelAnimationFrame(frame)
  frame = null
}
function sample(point: { x: number; y: number }) {
  const element = image.value
  if (!props.enabled || !element?.complete) return null
  const rect = element.getBoundingClientRect()
  return magnifierSample(
    {
      left: rect.left,
      top: rect.top,
      width: rect.width,
      height: rect.height,
      naturalWidth: element.naturalWidth,
      naturalHeight: element.naturalHeight,
    },
    point,
    { width: window.innerWidth, height: window.innerHeight },
    props.magnification,
  )
}
function draw() {
  frame = null
  const target = canvas.value
  const source = image.value
  const area = cursor ? sample(cursor) : null
  if (!area || !target || !source) {
    hide()
    return
  }
  if (!paintMagnifier(target, source, area, Math.min(2, window.devicePixelRatio || 1))) {
    hide()
    return
  }
  placement.value = area
  visible.value = true
}
function schedule() {
  if (frame === null) frame = requestAnimationFrame(draw)
}
function move(event: PointerEvent) {
  if (event.pointerType === 'touch' || !props.enabled) {
    hide()
    return
  }
  cursor = { x: event.clientX, y: event.clientY }
  schedule()
}
function wheel(event: WheelEvent) {
  const point = { x: event.clientX, y: event.clientY }
  if (!event.ctrlKey || !sample(point)) return
  event.preventDefault()
  emit(
    'magnification',
    Math.max(1.5, Math.min(5, props.magnification + (event.deltaY < 0 ? 0.25 : -0.25))),
  )
  cursor = point
  schedule()
}
function failed() {
  hide()
  emit('failure')
}
watch(() => [props.src, props.scale, props.enabled], hide)
onMounted(() => {
  window.addEventListener('scroll', hide, { capture: true, passive: true })
  window.addEventListener('resize', hide, { passive: true })
  window.addEventListener('blur', hide)
  document.addEventListener('visibilitychange', hide)
})
onScopeDispose(() => {
  hide()
  window.removeEventListener('scroll', hide, true)
  window.removeEventListener('resize', hide)
  window.removeEventListener('blur', hide)
  document.removeEventListener('visibilitychange', hide)
})
</script>

<template>
  <img
    ref="image"
    :src="src"
    :alt="alt"
    :style="{ width: `${scale * 100}%` }"
    draggable="false"
    @pointermove="move"
    @pointerleave="hide"
    @pointercancel="hide"
    @wheel="wheel"
    @error="failed"
  />
  <Teleport to="body">
    <div
      v-show="visible"
      class="hover-lens"
      aria-hidden="true"
      :style="{
        left: `${placement.left}px`,
        top: `${placement.top}px`,
        width: `${placement.width}px`,
        height: `${placement.height}px`,
      }"
    >
      <canvas ref="canvas" /><span>{{ magnification.toFixed(2).replace(/\.?0+$/, '') }}x</span>
    </div>
  </Teleport>
</template>

<style scoped>
img {
  display: block;
  max-width: none;
  height: auto;
  margin-inline: auto;
}

.hover-lens {
  position: fixed;
  z-index: var(--layer-magnifier);
  overflow: hidden;
  pointer-events: none;
  border: 2px solid var(--viewer-text);
  border-radius: 6px;
  box-sizing: border-box;
  background: var(--viewer-bg);
  box-shadow: var(--shadow-dialog);
}

canvas {
  display: block;
  width: 100%;
  height: 100%;
}

span {
  position: absolute;
  top: 7px;
  right: 8px;
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--viewer-chrome);
  color: var(--viewer-text);
  font-size: 14px;
}
</style>
