<script setup lang="ts">
import type { ChatPreferences } from './settingsApi'
const value = defineModel<ChatPreferences>('value', { required: true })
const modes: ChatPreferences['title_generation_mode'][] = ['本地规则', 'AI 自动生成']
const actions: ChatPreferences['followup_click_action'][] = ['填入输入框', '直接发送']
function mode(event: Event) {
  if (!(event.target instanceof HTMLSelectElement)) return
  const selected = event.target.value
  const choice = modes.find((item) => item === selected)
  if (choice) value.value = { ...value.value, title_generation_mode: choice }
}
function action(event: Event) {
  if (!(event.target instanceof HTMLSelectElement)) return
  const selected = event.target.value
  const choice = actions.find((item) => item === selected)
  if (choice) value.value = { ...value.value, followup_click_action: choice }
}
function text(field: 'title_generation_prompt' | 'followup_generation_prompt', event: Event) {
  if (event.target instanceof HTMLTextAreaElement)
    value.value = { ...value.value, [field]: event.target.value }
}
function number(field: 'task_temperature' | 'task_max_tokens', event: Event) {
  if (event.target instanceof HTMLInputElement)
    value.value = { ...value.value, [field]: event.target.valueAsNumber }
}
function enabled(event: Event) {
  if (event.target instanceof HTMLInputElement)
    value.value = { ...value.value, followup_generation_enabled: event.target.checked }
}
</script>
<template>
  <fieldset>
    <legend>对话标题与追问</legend>
    <p>
      只影响新生成的标题和追问。AI 模式会额外发送近期对话文字。服务连接、密钥和辅助模型由主机管理。
    </p>
    <label for="chat-title-mode">标题生成方式</label>
    <select id="chat-title-mode" :value="value.title_generation_mode" @change="mode">
      <option v-for="item in modes" :key="item" :value="item">{{ item }}</option>
    </select>
    <p>首轮提问后生成标题；手动设置的标题不会被自动覆盖。</p>
    <label for="chat-title-prompt">标题提示词</label>
    <textarea
      id="chat-title-prompt"
      :value="value.title_generation_prompt"
      rows="4"
      maxlength="100000"
      @input="text('title_generation_prompt', $event)"
    />
    <label
      ><input
        id="chat-followups-enabled"
        type="checkbox"
        :checked="value.followup_generation_enabled"
        @change="enabled"
      />回复后自动生成推荐追问</label
    >
    <label for="chat-followups-prompt">追问提示词</label>
    <textarea
      id="chat-followups-prompt"
      :value="value.followup_generation_prompt"
      rows="4"
      maxlength="100000"
      @input="text('followup_generation_prompt', $event)"
    />
    <p v-pre>模板可使用 {{ prompt }}（最近提问）及 {{ MESSAGES }}（最近对话）。</p>
    <label for="chat-followup-action">点击推荐追问</label>
    <select id="chat-followup-action" :value="value.followup_click_action" @change="action">
      <option v-for="item in actions" :key="item" :value="item">{{ item }}</option>
    </select>
    <p v-if="value.followup_click_action === '直接发送'">点击推荐问题会立即向 AI 发送该提问。</p>
    <label for="chat-task-temperature">标题／追问生成温度</label>
    <input
      id="chat-task-temperature"
      type="number"
      min="0"
      max="2"
      step="any"
      :value="value.task_temperature"
      @input="number('task_temperature', $event)"
    />
    <label for="chat-task-tokens">标题／追问输出 Token 上限</label>
    <input
      id="chat-task-tokens"
      type="number"
      min="32"
      max="800"
      step="1"
      :value="value.task_max_tokens"
      @input="number('task_max_tokens', $event)"
    />
    <p>标题最多使用 120 个 Token。这些设置不影响对话正文的回复长度。</p>
  </fieldset>
</template>
