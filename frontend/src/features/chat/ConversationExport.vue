<script setup lang="ts">
import { Download } from '@lucide/vue'
import { computed, onScopeDispose, ref, watch } from 'vue'
import type { ConversationDetail, LegacyConversationDetail } from './conversationsApi'
const props = defineProps<{ detail: ConversationDetail | LegacyConversationDetail }>()
const filename = computed(() =>
  props.detail.capability === 'legacy_unbound'
    ? `conversation-legacy-${props.detail.record_key}.json`
    : `conversation-${props.detail.conversation_id}-r${props.detail.revision}.json`,
)
const url = ref(''),
  error = ref('')
function clear() {
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
  error.value = ''
}
function prepare() {
  clear()
  if (!props.detail.messages.length) return
  try {
    // Export the already validated public snapshot, never the server's private JSON payload.
    const snapshot = {
      export_format: 'dental-conversation',
      export_version: 1,
      ...props.detail,
      safety_notice: '本结果仅供辅助参考，不能替代专业牙科医生诊断。',
    }
    url.value = URL.createObjectURL(
      new Blob([JSON.stringify(snapshot, null, 2)], {
        type: 'application/json;charset=utf-8',
      }),
    )
  } catch {
    error.value = '无法准备对话文件，请重试。'
  }
}
watch(() => props.detail, clear, { flush: 'sync' })
onScopeDispose(clear)
</script>
<template>
  <div aria-label="导出对话">
    <p v-if="detail.capability === 'legacy_unbound'">
      导出当前读取的旧对话；此记录未绑定结果版本。
    </p>
    <p v-else>导出当前显示的对话修订 {{ detail.revision }}，包含结果版本和旧版本标记。</p>
    <button class="button" type="button" :disabled="!detail.messages.length" @click="prepare">
      <Download :size="16" aria-hidden="true" />
      准备对话JSON
    </button>
    <p v-if="error" role="alert">{{ error }}</p>
    <a v-if="url" class="button" :href="url" :download="filename"
      ><Download :size="16" aria-hidden="true" />保存对话JSON</a
    >
  </div>
</template>
