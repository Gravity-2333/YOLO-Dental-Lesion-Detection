<script setup lang="ts">
import { RefreshCw, ScanSearch } from '@lucide/vue'
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import type { CasesApi, CaseDetail, CaseLifecycleState } from './casesApi'
import { readFailureMessage } from '@/shared/api/errors'
import { useAssetImage } from '@/shared/api/useAssetImage'
const props = defineProps<{
  api: CasesApi
  detail: CaseDetail
  reviewLocation: CaseLifecycleState['state'] | null
}>()
const asset = computed(() => props.detail.original_asset_id ?? null)
const image = useAssetImage(props.api, asset)
const failedUrl = ref<string | null>(null)
function imageFailed(event: Event) {
  const element = event.currentTarget
  if (element instanceof HTMLImageElement && element.src === image.url.value)
    failedUrl.value = element.src
}
function retryImage() {
  failedUrl.value = null
  void image.reload()
}
</script>
<template>
  <article class="snapshot" aria-label="病例快照">
    <h2>{{ detail.title || '未命名病例' }}</h2>
    <p>患者 {{ detail.patient_id }} · 病例 {{ detail.case_id }}</p>
    <p>
      {{ detail.time_basis === 'imported' ? '导入时间' : '保存时间' }}：{{
        new Date(detail.created_at).toLocaleString()
      }}
    </p>
    <p v-if="detail.note" class="note">{{ detail.note }}</p>
    <p v-if="detail.capability === 'summary_only'" role="status">
      此为旧摘要记录，缺少可重开的影像快照；不能据此进行框复核。
    </p>
    <template v-else>
      <p v-if="image.loading.value" role="status">正在读取已保存原图…</p>
      <div
        v-else-if="image.error.value || (failedUrl && failedUrl === image.url.value)"
        role="alert"
      >
        <p>
          {{
            image.error.value
              ? readFailureMessage(image.error.value)
              : '浏览器无法显示这张病例原图。'
          }}
        </p>
        <button class="button" type="button" @click="retryImage">
          <RefreshCw :size="16" aria-hidden="true" />重试影像读取
        </button>
      </div>
      <img
        v-else-if="image.url.value"
        :src="image.url.value"
        alt="病例已保存原图"
        @error="imageFailed"
      />
      <p v-else class="muted">此快照没有可用原图。</p>
      <ul>
        <li v-for="model in detail.models" :key="model.model_id">
          <strong>{{ model.display_name }}</strong>
          <p>保存的正式修订：{{ model.revision_id ?? '无，使用原始结果' }}</p>
          <RouterLink
            v-if="reviewLocation && detail.task_id && detail.image_id"
            class="button"
            :to="{
              path: '/review',
              query: {
                case: detail.case_id,
                patient: detail.patient_id,
                task: detail.task_id,
                image: detail.image_id,
                model: model.model_id,
                raw: model.raw_version,
              },
            }"
            ><ScanSearch :size="16" aria-hidden="true" />{{
              reviewLocation === 'trashed' ? '查看复核（只读）' : '打开当前复核'
            }}</RouterLink
          >
        </li>
      </ul>
      <p class="muted">读取已保存快照，不重新推理。当前复核页可能包含尚未提交的草稿。</p>
    </template>
    <section v-for="source in detail.legacy_sources" :key="source.source_id">
      <h3>旧记录 {{ source.case_number }}</h3>
      <p>原保存时间：{{ source.saved_at || '未记录' }}</p>
      <p class="note">{{ source.note }}</p>
      <details v-for="history in source.histories" :key="history.model_name">
        <summary>{{ history.model_name }} · {{ history.operations.length }} 条历史操作</summary>
        <ol>
          <li v-for="(operation, index) in history.operations" :key="index">
            {{ operation.at }} · {{ operation.action }} · {{ operation.box_id }}
          </li>
        </ol>
      </details>
    </section>
  </article>
</template>
<style scoped>
.snapshot {
  display: grid;
  gap: var(--space-4);
  padding: var(--space-5);
  overflow-wrap: anywhere;
}

img {
  display: block;
  max-width: 100%;
  max-height: 65vh;
  object-fit: contain;
}

ul,
ol {
  padding-left: var(--space-5);
}

li + li {
  margin-top: var(--space-3);
}

.note {
  white-space: pre-wrap;
}
</style>
