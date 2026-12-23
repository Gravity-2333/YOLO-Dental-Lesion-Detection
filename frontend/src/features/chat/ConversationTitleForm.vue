<script setup lang="ts">
import { Save, Undo2 } from '@lucide/vue'
import { nextTick, useTemplateRef } from 'vue'

const props = defineProps<{
  saved: string
  legacy?: boolean
  disabled: boolean
  conflict: boolean
  canSave: boolean
}>()
const emit = defineEmits<{ save: []; keep: []; discard: [] }>()
const title = defineModel<string>({ required: true })
const input = useTemplateRef<HTMLInputElement>('input')

async function choose(keep: boolean) {
  if (props.disabled) return
  if (keep) emit('keep')
  else emit('discard')
  await nextTick()
  input.value?.focus()
}
</script>

<template>
  <form class="title-form" @submit.prevent="!disabled && canSave && emit('save')">
    <div class="title-tools">
      <label class="field">
        {{ legacy ? '旧对话标题' : '对话标题' }}
        <input
          ref="input"
          v-model="title"
          maxlength="80"
          :disabled="disabled"
          :readonly="conflict"
        />
      </label>
      <button class="button" type="submit" :disabled="disabled || !canSave">
        <Save :size="16" aria-hidden="true" />
        {{ legacy ? '保存旧对话标题' : '保存对话标题' }}
      </button>
      <button
        v-if="!conflict && title !== saved"
        class="button"
        type="button"
        :disabled="disabled"
        @click="choose(false)"
      >
        <Undo2 :size="16" aria-hidden="true" />还原标题
      </button>
    </div>
    <div v-if="conflict" class="title-conflict" role="group" aria-label="核对对话标题">
      <p role="status">已保存的标题有变化。保留输入后仍需手动保存。</p>
      <dl>
        <div>
          <dt>已保存标题</dt>
          <dd>{{ saved }}</dd>
        </div>
        <div>
          <dt>我的标题</dt>
          <dd>{{ title || '（空白）' }}</dd>
        </div>
      </dl>
      <div class="button-row">
        <button type="button" class="button" :disabled="disabled" @click="choose(true)">
          保留我的标题
        </button>
        <button type="button" class="button" :disabled="disabled" @click="choose(false)">
          使用已保存标题
        </button>
      </div>
    </div>
    <p v-else-if="title !== saved" class="muted" role="status">
      <template v-if="!title.trim()">标题不能为空。</template>
      <template v-else-if="legacy && !canSave">整理空格后与已保存标题相同。</template>
      <template v-else>标题未保存。刷新页面或退出登录会清除草稿。</template>
    </p>
  </form>
</template>

<style scoped>
.title-form,
.title-conflict {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
}

.title-form {
  margin-block: var(--space-3);
}

.title-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: var(--space-2);
}

.title-tools .field {
  min-width: 0;
  width: min(100%, 26rem);
}

.title-conflict {
  padding: var(--space-3);
  color: var(--notice-text);
  background: var(--notice-bg);
  border: 1px solid var(--notice-border);
  border-radius: var(--radius-md);
}

.title-conflict dl {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 18rem), 1fr));
  margin: 0;
  gap: var(--space-2);
}

.title-conflict dt {
  font-size: 14px;
}

.title-conflict dd {
  margin: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-weight: 600;
}
</style>
