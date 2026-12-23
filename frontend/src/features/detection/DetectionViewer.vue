<script setup lang="ts">
import { Columns2, Image, RefreshCw, Scan, ScanSearch, ZoomIn, ZoomOut } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import type { DetectionApi, TaskItem, TaskModel } from './detectionApi'
import { useAssetImage } from './useAssetImage'
import HoverImage from './HoverImage.vue'
import ImageComparison from './ImageComparison.vue'
import { useCategoryVisibility } from './useCategoryVisibility'
import type { components } from '@/shared/api/generated/schema'

const props = defineProps<{
  api: DetectionApi
  taskId?: string | null
  item: TaskItem | null
  model: TaskModel | null
  modelOrder?: readonly string[]
  defaults?: components['schemas']['ViewingPreferences']
}>()
const role = ref<'original' | 'input' | 'annotated' | 'compare'>('original')
const context = computed(() =>
  props.taskId && props.item?.image_id && props.model
    ? {
        task: props.taskId,
        image: props.item.image_id,
        model: props.model.model_id,
        version: props.model.raw_version,
      }
    : null,
)
const annotated = computed(() => role.value === 'annotated')
const visibility = useCategoryVisibility(props.api, context, annotated)
const asset = computed(() =>
  role.value === 'compare' || (annotated.value && visibility.filtered.value)
    ? null
    : role.value === 'original'
      ? (props.item?.image_id ?? null)
      : role.value === 'input'
        ? (props.model?.model_input_asset_id ?? null)
        : (props.model?.annotated_asset_id ?? null),
)
const comparison = computed(() => {
  const models = [...(props.item?.result_refs?.models ?? [])].filter(
    (model) => model.annotated_asset_id,
  )
  const order = props.modelOrder ?? models.map((model) => model.model_id)
  models.sort((a, b) => {
    const first = order.indexOf(a.model_id),
      second = order.indexOf(b.model_id)
    return (first < 0 ? order.length : first) - (second < 0 ? order.length : second)
  })
  const first = models[0],
    second = models[1]
  if (!first?.annotated_asset_id) return null
  const before = second ? first.annotated_asset_id : props.item?.image_id
  const after = second?.annotated_asset_id ?? first.annotated_asset_id
  if (!before || !after) return null
  return {
    before,
    after,
    beforeLabel: second ? `${first.model_id} 原始标注` : '规范原图',
    afterLabel: `${second?.model_id ?? first.model_id} 原始标注`,
  }
})
const magnifier = ref(props.defaults?.magnifier_enabled ?? true)
watch(
  () => props.defaults,
  (value) => {
    if (value) magnifier.value = value.magnifier_enabled
  },
)
const lensZoom = ref(2.5)
const storedImage = useAssetImage(props.api, asset)
const image = {
  url: computed(() =>
    annotated.value && visibility.filtered.value ? visibility.url.value : storedImage.url.value,
  ),
  loading: computed(() =>
    annotated.value && visibility.filtered.value
      ? visibility.loading.value
      : storedImage.loading.value,
  ),
  error: computed(() =>
    annotated.value && visibility.filtered.value ? visibility.error.value : storedImage.error.value,
  ),
  reload() {
    return annotated.value && visibility.filtered.value ? visibility.reload() : storedImage.reload()
  },
}
const zoom = ref(1)
const broken = ref(false)
watch(asset, () => {
  zoom.value = 1
  broken.value = false
})
watch(image.url, () => {
  broken.value = false
})
</script>

<template>
  <section class="image-viewer" aria-label="检测影像查看">
    <div class="viewer-toolbar role-toolbar" role="group" aria-label="影像角色">
      <button type="button" :aria-pressed="role === 'original'" @click="role = 'original'">
        <Image :size="16" aria-hidden="true" />
        规范原图
      </button>
      <button type="button" :aria-pressed="role === 'input'" @click="role = 'input'">
        <Scan :size="16" aria-hidden="true" />
        实际入模图
      </button>
      <button type="button" :aria-pressed="role === 'annotated'" @click="role = 'annotated'">
        <ScanSearch :size="16" aria-hidden="true" />
        检测结果图
      </button>
      <button
        type="button"
        :aria-pressed="role === 'compare'"
        :disabled="!comparison"
        @click="role = 'compare'"
      >
        <Columns2 :size="16" aria-hidden="true" />
        滑动对比
      </button>
    </div>
    <fieldset v-if="role === 'annotated' && context" class="category-visibility">
      <legend>显示类别</legend>
      <p v-if="visibility.reading.value" role="status">正在读取类别…</p>
      <div v-else-if="visibility.readError.value" role="alert">
        {{ visibility.readError.value.message }}
        <button type="button" @click="visibility.read">
          <RefreshCw :size="16" aria-hidden="true" />重新读取类别
        </button>
      </div>
      <label v-for="category in visibility.categories.value" :key="category">
        <input
          type="checkbox"
          :checked="visibility.selected.value.includes(category)"
          @change="visibility.toggle(category)"
        />
        {{ category }}
      </label>
      <p
        v-if="
          !visibility.reading.value &&
          !visibility.readError.value &&
          !visibility.categories.value.length
        "
      >
        当前模型没有检测框。
      </p>
      <p>只改变本图标注显示；明细表、复核、导出和滑动对比保留完整结果。</p>
    </fieldset>
    <div class="image-stage">
      <ImageComparison
        v-if="role === 'compare' && comparison"
        :key="`${comparison.before}/${comparison.after}`"
        :api="api"
        :before-asset="comparison.before"
        :after-asset="comparison.after"
        :before-label="comparison.beforeLabel"
        :after-label="comparison.afterLabel"
      />
      <p v-else-if="role === 'compare'">当前没有可用于滑动对比的影像。</p>
      <p v-else-if="image.loading.value" role="status">正在读取影像…</p>
      <div v-else-if="image.error.value || broken" class="image-message" role="alert">
        <p>{{ image.error.value?.message ?? '浏览器无法显示此影像。' }}</p>
        <button class="button" type="button" @click="image.reload">
          <RefreshCw :size="16" aria-hidden="true" />重新读取影像
        </button>
      </div>
      <HoverImage
        v-else-if="image.url.value"
        :src="image.url.value"
        alt="当前选定影像；检测结果图包含模型标注"
        :scale="zoom"
        :enabled="magnifier"
        :magnification="lensZoom"
        @magnification="lensZoom = $event"
        @failure="broken = true"
      />
      <p v-else>{{ item ? '所选影像尚未生成或暂时无法查看。' : '请先从任务中选择一张影像。' }}</p>
    </div>
    <div class="viewer-toolbar">
      <span
        >影像 {{ item ? item.ordinal + 1 : '—' }} ·
        {{ role === 'compare' ? '滑动对比' : (model?.model_id ?? '尚无模型结果') }}</span
      >
      <div v-if="role !== 'compare'" class="button-row">
        <button type="button" :aria-pressed="magnifier" @click="magnifier = !magnifier">
          <ZoomIn :size="16" aria-hidden="true" /> 悬浮放大镜{{ magnifier ? '：开' : '：关' }}
        </button>
        <button
          type="button"
          :disabled="!image.url.value || zoom <= 0.25"
          @click="zoom = Math.max(0.25, zoom / 1.25)"
        >
          <ZoomOut :size="16" aria-hidden="true" />
          缩小
        </button>
        <button type="button" :disabled="!image.url.value" @click="zoom = 1">
          <Scan :size="16" aria-hidden="true" />适应宽度
        </button>
        <button
          type="button"
          :disabled="!image.url.value || zoom >= 4"
          @click="zoom = Math.min(4, zoom * 1.25)"
        >
          <ZoomIn :size="16" aria-hidden="true" />
          放大
        </button>
      </div>
    </div>
    <p class="viewer-hint">
      <template v-if="role !== 'compare'"
        >鼠标悬停可局部放大，Ctrl+滚轮调整倍率。触摸设备可整体缩放和滚动。</template
      >
      标注图展示模型原始结果。人工正式复核可在结果明细中查看。
    </p>
  </section>
</template>

<style scoped>
.image-viewer {
  background: var(--viewer-bg);
  color: var(--viewer-text);
  border: 1px solid var(--viewer-border);
  border-radius: var(--radius-md);
  overflow: clip;
  min-width: 0;
}

.viewer-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  background: var(--viewer-chrome);
  padding: var(--space-3);
  font-size: 14px;
}

.viewer-toolbar button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  min-height: 44px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--viewer-border);
  border-radius: var(--radius-md);
  background: var(--viewer-chrome);
  color: var(--viewer-text);
}

.viewer-toolbar button > svg {
  flex-shrink: 0;
}

.viewer-toolbar button[aria-pressed='true'] {
  background: var(--viewer-control);
}

.role-toolbar {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

.role-toolbar button {
  border: 0;
  border-radius: 0;
  color: var(--viewer-muted);
  padding-inline: var(--space-1);
}

.role-toolbar button[aria-pressed='true'] {
  color: var(--viewer-text);
  box-shadow: inset 0 -3px var(--viewer-text);
}

.image-stage {
  max-height: min(65vh, 680px);
  min-height: min(120px, 24vh);
  overflow: auto;
  display: block;
  padding: var(--space-3);
}

.image-stage > p,
.image-message {
  padding: var(--space-6);
}

.viewer-hint {
  color: var(--viewer-muted);
  font-size: 14px;
  padding: var(--space-3);
}

.category-visibility {
  margin: var(--space-3);
  padding: var(--space-3);
  border: 1px solid var(--viewer-border);
}

.category-visibility label {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  margin-right: var(--space-3);
  gap: var(--space-2);
}

@media (width <= 760px), (1100px < width < 1180px) {
  .role-toolbar {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
