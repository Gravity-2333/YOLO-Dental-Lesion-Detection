<script setup lang="ts">
import { SlidersHorizontal } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import type { TaskDetail } from './detectionApi'
import type { components } from '@/shared/api/generated/schema'

const props = defineProps<{
  task: TaskDetail
  defaults: components['schemas']['ViewingPreferences']
}>()
const visible = ref(props.defaults.show_summary)
watch(
  () => props.defaults,
  (value) => {
    visible.value = value.show_summary
  },
)
const inputSizes = computed(
  () =>
    (props.task.parameters?.models ?? [])
      .map((model) => `${model.model_id}：${model.input_size ?? '未记录'}`)
      .join('；') || '未记录',
)
const classMaps = computed(
  () =>
    (props.task.parameters?.models ?? [])
      .map(
        (model) =>
          `${model.model_id}：${
            Object.entries(model.class_map ?? {})
              .map(([key, value]) => `${key}=${value}`)
              .join('、') || '未记录'
          }`,
      )
      .join('；') || '未记录',
)
</script>

<template>
  <section class="panel task-summary" aria-label="已保存任务的参数摘要">
    <button class="button" type="button" :aria-expanded="visible" @click="visible = !visible">
      <SlidersHorizontal :size="16" aria-hidden="true" />
      {{ visible ? '收起参数摘要' : '显示参数摘要' }}
    </button>
    <template v-if="visible">
      <p>这里显示提交任务时的参数。之后修改检测配置或偏好不会影响该任务。</p>
      <dl v-if="task.parameters">
        <dt>置信度阈值</dt>
        <dd>{{ task.parameters.conf }}</dd>
        <dt>IoU 阈值</dt>
        <dd>{{ task.parameters.iou }}</dd>
        <dt>设备选择 / 实际设备</dt>
        <dd>{{ task.parameters.device }} / {{ task.resolved_device ?? '未记录' }}</dd>
        <dt>受理时 CUDA 可用</dt>
        <dd>
          {{
            task.parameters.cuda_available === null || task.parameters.cuda_available === undefined
              ? '未记录'
              : task.parameters.cuda_available
                ? '是'
                : '否'
          }}
        </dd>
        <dt>CLAHE 增强</dt>
        <dd>{{ task.parameters.use_clahe ? '开' : '关' }}</dd>
        <dt>此任务自动保存病例</dt>
        <dd>{{ task.parameters.auto_save ? '开' : '关' }}</dd>
        <dt>模型</dt>
        <dd>{{ task.model_ids?.join('、') || '未记录' }}</dd>
        <dt>推理尺寸</dt>
        <dd>{{ inputSizes }}</dd>
        <dt>受理时类别映射</dt>
        <dd>{{ classMaps }}</dd>
      </dl>
      <p v-else>此任务未记录完整参数，不能用当前设置补填。</p>
    </template>
  </section>
</template>

<style scoped>
.task-summary {
  margin-top: var(--space-4);
  padding: var(--space-4);
}

dl {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 2fr);
  gap: var(--space-2);
}

dd {
  margin: 0;
  overflow-wrap: anywhere;
}

@media (width <= 480px) {
  dl {
    grid-template-columns: minmax(0, 1fr);
  }

  dd + dt {
    margin-top: var(--space-2);
  }
}
</style>
