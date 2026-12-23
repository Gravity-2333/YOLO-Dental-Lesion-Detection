<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ value: string }>()
const chunks = computed(() => props.value.match(/.{1,16}/gsu))
</script>
<template>
  <span class="report-identifier"
    ><template v-for="(part, index) in chunks" :key="index"
      ><wbr v-if="index" />{{ part }}</template
    ></span
  >
</template>
<style scoped>
.report-identifier {
  display: inline-block;
  max-width: 100%;
  vertical-align: top;
  font-size: 14px;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
  user-select: all;
}
</style>
