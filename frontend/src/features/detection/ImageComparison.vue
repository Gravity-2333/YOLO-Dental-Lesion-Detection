<script setup lang="ts">
import { RefreshCw } from '@lucide/vue'
import { computed, reactive, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { readFailureMessage } from '@/shared/api/errors'
import type { DetectionApi } from './detectionApi'
import { useAssetImage } from './useAssetImage'

const props = defineProps<{
  api: DetectionApi
  beforeAsset: string
  afterAsset: string
  beforeLabel: string
  afterLabel: string
}>()
function imageSide(asset: () => string) {
  const image = useAssetImage(props.api, computed(asset))
  const size = shallowRef<{ width: number; height: number } | null>(null)
  const broken = ref(false)
  const failure = computed(() => {
    if (image.error.value) return readFailureMessage(image.error.value)
    return broken.value ? '浏览器无法显示此影像。' : ''
  })
  const pending = computed(
    () => image.loading.value || (!!image.url.value && !size.value && !broken.value),
  )
  watch(
    image.url,
    () => {
      size.value = null
      broken.value = false
    },
    { flush: 'sync' },
  )
  function decoded(event: Event) {
    const element = event.currentTarget
    if (!(element instanceof HTMLImageElement) || element.getAttribute('src') !== image.url.value)
      return
    broken.value = event.type === 'error' || !element.naturalWidth || !element.naturalHeight
    size.value = broken.value
      ? null
      : { width: element.naturalWidth, height: element.naturalHeight }
  }
  return reactive({ url: image.url, size, failure, pending, decoded, reload: image.reload })
}
const before = imageSide(() => props.beforeAsset)
const after = imageSide(() => props.afterAsset)
const layers = computed(() => [
  { name: '左图', label: props.beforeLabel, image: before },
  { name: '右图', label: props.afterLabel, image: after },
])
const failed = computed(() => layers.value.filter((layer) => layer.image.failure))
const mismatch = computed(
  () =>
    !!before.size &&
    !!after.size &&
    (before.size.width !== after.size.width || before.size.height !== after.size.height),
)
const ready = computed(() => !!before.size && !!after.size && !mismatch.value)
const loading = computed(() => before.pending || after.pending)
const position = ref(50)
const divider = useTemplateRef<HTMLInputElement>('divider')
const retryButton = useTemplateRef<HTMLButtonElement>('retryButton')
let restoreFocus = false
watch([() => props.beforeAsset, () => props.afterAsset], () => {
  position.value = 50
})
watch(
  [loading, ready],
  () => {
    if (loading.value || !restoreFocus) return
    restoreFocus = false
    if (document.activeElement === document.body)
      (ready.value ? divider.value : retryButton.value)?.focus({ preventScroll: true })
  },
  { flush: 'post' },
)
function reload(event: MouseEvent) {
  restoreFocus = event.detail === 0 && event.currentTarget === document.activeElement
  const targets = mismatch.value ? layers.value : failed.value
  for (const layer of targets) void layer.image.reload()
}
</script>

<template>
  <div class="comparison" role="region" aria-label="滑动影像对比">
    <p v-if="loading" role="status">正在读取对比影像…</p>
    <div v-if="failed.length || mismatch" class="comparison-feedback" role="alert">
      <p v-for="layer in failed" :key="layer.name">
        {{ layer.name }}读取失败。{{ layer.image.failure }}
      </p>
      <p v-if="mismatch">两张影像尺寸不一致，已分别显示。</p>
      <button ref="retryButton" class="button" type="button" @click="reload">
        <RefreshCw :size="16" aria-hidden="true" />{{
          failed.length === 1 ? `重新读取${failed[0]?.name}` : '重新读取对比影像'
        }}
      </button>
    </div>
    <template v-if="ready">
      <div class="comparison-controls" role="group" aria-label="对比位置">
        <button type="button" :aria-pressed="position === 100" @click="position = 100">
          只看左图
        </button>
        <button type="button" :aria-pressed="position === 50" @click="position = 50">
          对半显示
        </button>
        <button type="button" :aria-pressed="position === 0" @click="position = 0">只看右图</button>
      </div>
      <div class="comparison-labels">
        <span>左图 · {{ beforeLabel }}</span
        ><span class="comparison-label-after">右图 · {{ afterLabel }}</span>
      </div>
    </template>
    <div :class="{ 'comparison-stage': ready, 'comparison-separate': mismatch }">
      <figure v-for="(layer, index) in layers" v-show="layer.image.size" :key="layer.name">
        <figcaption v-if="!ready && layer.image.size">
          {{ layer.name }} · {{ layer.label }} · {{ layer.image.size.width }} ×
          {{ layer.image.size.height }}
        </figcaption>
        <img
          v-if="layer.image.url && !layer.image.failure"
          :key="layer.image.url"
          :class="{ 'after-image': index === 1 }"
          :src="layer.image.url"
          :alt="layer.label"
          :style="ready && index === 1 ? { clipPath: `inset(0 0 0 ${position}%)` } : undefined"
          draggable="false"
          @load="layer.image.decoded"
          @error="layer.image.decoded"
        />
      </figure>
      <div
        v-if="ready"
        class="comparison-divider"
        :style="{ left: `${position}%` }"
        aria-hidden="true"
      >
        <span>↔</span>
      </div>
      <input
        v-if="ready"
        ref="divider"
        v-model.number="position"
        class="comparison-range"
        type="range"
        min="0"
        max="100"
        step="1"
        :aria-label="`拖动比较 ${beforeLabel} 与 ${afterLabel}`"
        :aria-valuetext="`左图 ${position}%，右图 ${100 - position}%`"
      />
    </div>
    <p v-if="ready" class="comparison-caption">
      拖动分隔线查看差异 · {{ position }}%（键盘左右方向键可调整）
    </p>
  </div>
</template>

<style scoped>
.comparison {
  min-width: 0;
}

.comparison-feedback {
  display: grid;
  justify-items: start;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}

.comparison-controls {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.comparison-controls button {
  min-height: 44px;
  padding-inline: var(--space-2);
  color: var(--viewer-text);
  background: var(--viewer-chrome);
  border: 1px solid var(--viewer-border);
  border-radius: var(--radius-md);
}

.comparison-controls button[aria-pressed='true'] {
  background: var(--viewer-control);
}

.comparison-labels {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
  padding-block: var(--space-2);
  font-size: 14px;
  overflow-wrap: anywhere;
}

.comparison-labels span {
  flex: 1;
}

.comparison-label-after {
  text-align: right;
}

.comparison-stage {
  position: relative;
  width: 100%;
  overflow: clip;
  border: 1px solid var(--viewer-border);
  border-radius: var(--radius-md);
  user-select: none;
}

.comparison-separate {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr));
  gap: var(--space-3);
}

figure {
  min-width: 0;
  margin: 0;
}

figcaption {
  padding-block: var(--space-2);
  color: var(--viewer-muted);
  overflow-wrap: anywhere;
}

img {
  width: 100%;
  height: auto;
  display: block;
  max-width: none;
}

.comparison-stage figure + figure {
  position: absolute;
  inset: 0;
}

.comparison-divider {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 2px;
  transform: translateX(-1px);
  background: var(--viewer-text);
  pointer-events: none;
}

.comparison-divider span {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  background: var(--viewer-chrome);
  border: 2px solid var(--viewer-text);
  border-radius: 50%;
  color: var(--viewer-text);
}

.comparison-range {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  margin: 0;
  cursor: ew-resize;
  opacity: 0;
}

.comparison-stage:focus-within {
  outline: 3px solid var(--accent);
  outline-offset: 3px;
}

.comparison-caption {
  padding-block: var(--space-3);
  color: var(--viewer-muted);
  font-size: 14px;
}
</style>
