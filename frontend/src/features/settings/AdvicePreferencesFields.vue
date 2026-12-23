<script setup lang="ts">
import type { AdvicePreferences } from './settingsApi'

const value = defineModel<AdvicePreferences>('value', { required: true })
const styles: AdvicePreferences['advice_style'][] = ['简洁版', '医生版', '患者版']
function changeStyle(event: Event) {
  if (!(event.target instanceof HTMLSelectElement)) return
  const selected = event.target.value
  const style = styles.find((item) => item === selected)
  if (style) value.value = { ...value.value, advice_style: style }
}
function changePrompt(event: Event) {
  if (event.target instanceof HTMLTextAreaElement)
    value.value = { ...value.value, custom_prompt: event.target.value }
}
</script>
<template>
  <fieldset>
    <legend>AI 建议偏好</legend>
    <p>只影响新生成的建议。服务地址和密钥由主机管理。</p>
    <label for="advice-style-preference">建议风格</label>
    <select id="advice-style-preference" :value="value.advice_style" @change="changeStyle">
      <option v-for="style in styles" :key="style" :value="style">{{ style }}</option>
    </select>
    <label for="advice-prompt-preference">自定义建议提示词</label>
    <textarea
      id="advice-prompt-preference"
      :value="value.custom_prompt"
      rows="6"
      maxlength="100000"
      @input="changePrompt"
    />
  </fieldset>
</template>
