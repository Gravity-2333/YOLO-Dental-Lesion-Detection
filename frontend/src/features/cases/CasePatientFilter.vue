<script setup lang="ts">
import { ChevronLeft, ChevronRight } from '@lucide/vue'
import { nextTick, ref, useId, watch } from 'vue'
import type { CasesApi, Patient } from './casesApi'
import { readFailureMessage } from '@/shared/api/errors'
import { usePatientDirectory } from './usePatientDirectory'
import PatientSearchForm from './PatientSearchForm.vue'
const props = defineProps<{
  api: CasesApi
  selected: Patient | null
  subject?: string
  disabled?: boolean
  generation: number
}>()
const pickerId = useId()
const toggleButton = ref<HTMLButtonElement | null>(null)
const emit = defineEmits<{ select: [patient: Patient | null] }>()
const opened = ref(false)
const { input, editing, result, loading, error, keyword, requestedPage, load, cancel } =
  usePatientDirectory((page, signal, term) => props.api.patients(page, signal, term))
function close() {
  cancel()
  opened.value = false
}
function toggle() {
  if (props.disabled) return
  if (opened.value) close()
  else {
    opened.value = true
    void load()
  }
}
async function choose(patient: Patient | null) {
  if (props.disabled || (patient && editing.value)) return
  emit('select', patient)
  close()
  await nextTick()
  toggleButton.value?.focus({ preventScroll: true })
}
watch([() => props.generation, () => props.selected?.updated_at], () => {
  if (opened.value) void load()
})
</script>
<template>
  <div class="patient-filter">
    <div class="filter-heading">
      <span v-if="selected" class="filter-patient">
        {{ selected.display_name }}{{ selected.archived ? '（已归档）' : '' }}
        <small>
          <template v-if="selected.external_reference"
            >外部编号 {{ selected.external_reference }} ·
          </template>
          档案 ID {{ selected.patient_id }}
        </small>
      </span>
      <span v-else>全部患者</span>
      <button
        ref="toggleButton"
        class="button"
        type="button"
        :aria-expanded="opened"
        :aria-controls="pickerId"
        :disabled="disabled"
        @click="toggle"
      >
        {{ opened ? '收起患者选择' : '选择患者' }}
      </button>
      <slot />
      <button
        v-if="selected"
        class="button"
        type="button"
        :disabled="disabled"
        @click="choose(null)"
      >
        查看全部患者{{ subject ?? '病例' }}
      </button>
    </div>
    <section v-if="opened" :id="pickerId" aria-label="选择筛选患者" :aria-busy="loading">
      <p class="muted">也可以查找已归档的患者。</p>
      <PatientSearchForm
        v-model="input"
        :editing="editing"
        :disabled="disabled"
        @search="(term) => load(1, term)"
      />
      <p v-if="!editing && loading" role="status">正在读取患者…</p>
      <div v-if="!editing && error" role="alert">
        <p>{{ readFailureMessage(error) }}</p>
        <button class="button" type="button" :disabled="disabled" @click="load()">
          重试第 {{ requestedPage }} 页患者
        </button>
      </div>
      <ul v-if="result?.items.length">
        <li v-for="patient in result.items" :key="patient.patient_id">
          <button
            class="button patient-choice"
            type="button"
            :aria-pressed="selected?.patient_id === patient.patient_id"
            :disabled="disabled || loading || !!error"
            @click="choose(patient)"
          >
            <strong>{{ patient.display_name }}{{ patient.archived ? '（已归档）' : '' }}</strong>
            <span v-if="patient.external_reference">{{ patient.external_reference }}</span>
            <small>档案 ID {{ patient.patient_id }}</small>
          </button>
        </li>
      </ul>
      <p v-else-if="result && !error && !loading">
        {{ keyword ? '没有找到符合条件的患者。' : '暂无患者。' }}
      </p>
      <div v-if="result" class="filter-heading">
        <span
          >{{ keyword ? '「' + keyword + '」 · ' : ''
          }}<template v-if="result.total > result.page_size">第 {{ result.page }} 页 · </template>共
          {{ result.total }} 位</span
        >
        <button
          v-if="result.total > result.page_size"
          class="button"
          type="button"
          :disabled="disabled || loading || result.page <= 1"
          @click="load(result.page - 1)"
        >
          <ChevronLeft :size="16" aria-hidden="true" />
          上一页患者
        </button>
        <button
          v-if="result.total > result.page_size"
          class="button"
          type="button"
          :disabled="disabled || loading || result.page * result.page_size >= result.total"
          @click="load(result.page + 1)"
        >
          <ChevronRight :size="16" aria-hidden="true" />
          下一页患者
        </button>
      </div>
    </section>
  </div>
</template>
<style scoped>
.patient-filter {
  padding: var(--space-4) var(--space-5);
  border-top: 1px solid var(--border);
}

.filter-heading {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  overflow-wrap: anywhere;
}

section {
  display: grid;
  gap: var(--space-3);
  margin-top: var(--space-4);
}

ul {
  list-style: none;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr));
  gap: var(--space-3);
}

.patient-choice {
  display: grid;
  justify-content: stretch;
  justify-items: start;
  gap: var(--space-1);
  width: 100%;
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
}

.patient-choice[aria-pressed='true'] {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.filter-patient small,
.patient-choice small {
  display: block;
  color: var(--text-secondary);
  font-weight: 400;
}
</style>
