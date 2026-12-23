<script setup lang="ts">
import { Send } from '@lucide/vue'
import { computed, ref, useTemplateRef, watch } from 'vue'

const props = defineProps<{ disabled: boolean; followups: string[]; direct: boolean }>()
const emit = defineEmits<{ send: []; followup: [question: string] }>()
const message = defineModel<string>({ required: true })
const input = useTemplateRef<HTMLTextAreaElement>('input')
const replacement = ref('')
const canReplace = computed(
  () => !props.disabled && !props.direct && props.followups.includes(replacement.value),
)
watch(canReplace, (allowed) => {
  if (!allowed) replacement.value = ''
})
function fill(question: string) {
  message.value = question
  replacement.value = ''
  input.value?.focus()
}
function choose(question: string) {
  if (props.disabled || !props.followups.includes(question)) return
  if (props.direct) emit('followup', question)
  else if (message.value && message.value !== question) replacement.value = question
  else fill(question)
}
function keepDraft() {
  replacement.value = ''
  input.value?.focus()
}
</script>
<template>
  <section v-if="followups.length" class="followups" aria-label="推荐追问">
    <p>{{ direct ? '点击问题将直接发送给 AI。' : '点击问题填入提问框，可修改后发送。' }}</p>
    <div class="button-row">
      <button
        v-for="question in followups"
        :key="question"
        class="button"
        type="button"
        :disabled="disabled"
        @click="choose(question)"
      >
        {{ question }}
      </button>
    </div>
    <div
      v-if="replacement && canReplace"
      class="replace-question"
      role="group"
      aria-label="替换未发送的提问"
    >
      <p>输入框内已有草稿。要替换为“{{ replacement }}”吗？</p>
      <div class="button-row">
        <button class="button" type="button" @click="keepDraft">保留我的提问</button>
        <button class="button" type="button" @click="fill(replacement)">替换为这条追问</button>
      </div>
    </div>
  </section>
  <form class="question-form" @submit.prevent="!disabled && message.trim() && emit('send')">
    <label class="field"
      >我的提问
      <textarea
        ref="input"
        v-model="message"
        rows="3"
        maxlength="20000"
        :disabled="disabled"
        @input="replacement = ''"
      />
    </label>
    <p v-if="message" class="muted">草稿仅在本标签页暂存。刷新页面或退出登录会清除。</p>
    <button class="button button-primary" type="submit" :disabled="disabled || !message.trim()">
      <Send :size="16" aria-hidden="true" />发送提问
    </button>
  </form>
</template>
<style scoped>
.followups,
.replace-question,
.question-form {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
  margin-block: var(--space-3);
}

.replace-question {
  margin: 0;
  padding: var(--space-3);
  border: 1px solid var(--notice-border);
  border-radius: var(--radius-md);
  background: var(--notice-bg);
}

.followups .button {
  max-width: 100%;
  white-space: normal;
  overflow-wrap: anywhere;
  text-align: start;
}

.question-form > .button {
  justify-self: start;
}
</style>
