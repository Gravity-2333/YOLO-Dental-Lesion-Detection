<script setup lang="ts">
import { ChevronLeft, ChevronRight, RefreshCw, UserPlus } from '@lucide/vue'
import { computed, nextTick, onMounted, onScopeDispose, ref, shallowRef, useId, watch } from 'vue'
import type { DetectionApi, Patient } from './detectionApi'
import { useWriteCommand } from './useWriteCommand'
import { ApiFailure, readFailureMessage } from '@/shared/api/errors'
import { usePatientDirectory } from '@/features/cases/usePatientDirectory'
import PatientSearchForm from '@/features/cases/PatientSearchForm.vue'

const props = defineProps<{
  api: DetectionApi
  writable: boolean
  disabled: boolean
  confirmChange: (nextName: string) => boolean
}>()
const emit = defineEmits<{ select: [patient: Patient | null]; lock: [locked: boolean] }>()
const selected = shallowRef<Patient | null>(null)
const selectId = useId()
const patientSelect = ref<HTMLSelectElement | null>(null)
const {
  input,
  editing,
  result,
  loading,
  error: loadError,
  requestedPage,
  keyword,
  load,
} = usePatientDirectory(
  (page, signal, term) => props.api.patients(page, signal, term),
  checkSelection,
)
const pinned = computed(() =>
  selected.value &&
  !result.value?.items.some((item) => item.patient_id === selected.value?.patient_id)
    ? selected.value
    : null,
)
const onlyMatch = computed(() => {
  const match = keyword.value && result.value?.total === 1 ? result.value.items[0] : null
  return match && match.patient_id !== selected.value?.patient_id ? match : null
})
const page = computed(() => result.value?.page ?? 1)
const multiplePages = computed(() => !!result.value && result.value.total > result.value.page_size)
const notice = ref('')
const name = ref('')
const reference = ref('')
const create = useWriteCommand(props.api.createPatient)
watch(
  computed(() => create.locked.value || loading.value),
  (value) => emit('lock', value),
  { flush: 'sync' },
)
async function checkSelection(items: Patient[], signal: AbortSignal) {
  if (!selected.value) return
  const id = selected.value.patient_id
  let current = items.find((patient) => patient.patient_id === id)
  if (!current) {
    try {
      current = await props.api.patient(id, signal)
    } catch (error) {
      if (!(error instanceof ApiFailure) || error.status !== 404) throw error
    }
  }
  signal.throwIfAborted()
  select(current && !current.archived ? current : null)
  if (!selected.value) notice.value = '先前选择的患者已归档或不可用，请重新选择。'
}
function select(patient: Patient | null) {
  selected.value = patient
  notice.value = ''
  emit('select', patient)
}
function patientLabel(patient: Patient) {
  return [patient.display_name, patient.external_reference, patient.patient_id]
    .filter(Boolean)
    .join(' · ')
}
function choosePatient(next: Patient | null) {
  if (props.disabled || create.locked.value || editing.value || loading.value || loadError.value)
    return false
  const identity = next ? patientLabel(next) : ''
  if (next?.patient_id !== selected.value?.patient_id && !props.confirmChange(identity))
    return false
  select(next)
  return true
}
async function linkMatch() {
  if (!onlyMatch.value || !choosePatient(onlyMatch.value)) return
  await nextTick()
  patientSelect.value?.focus()
}
function choose(event: Event) {
  const input = event.target as HTMLSelectElement
  const next =
    selected.value?.patient_id === input.value
      ? selected.value
      : (result.value?.items.find((patient) => patient.patient_id === input.value) ?? null)
  if (!choosePatient(next)) input.value = selected.value?.patient_id ?? ''
}
async function save(retry = false) {
  if (!props.writable || props.disabled || create.busy.value || loading.value) return
  if (
    !retry &&
    (create.locked.value || !name.value.trim() || !props.confirmChange(name.value.trim()))
  )
    return
  const created = retry
    ? await create.retry()
    : await create.execute({
        display_name: name.value,
        external_reference: reference.value,
        notes: '',
      })
  if (created) {
    select(created)
    name.value = ''
    reference.value = ''
    await load(1)
    if (selected.value?.patient_id === created.patient_id)
      notice.value = `已创建并关联「${selected.value.display_name}」。`
  }
}
onMounted(() => {
  void load()
})
onScopeDispose(() => {
  emit('lock', false)
})
</script>

<template>
  <fieldset class="patient-picker" :disabled="disabled || create.locked.value">
    <legend>关联患者</legend>
    <div class="patient-fields">
      <div class="patient-finder">
        <PatientSearchForm v-model="input" :editing="editing" @search="(term) => load(1, term)" />
        <button
          v-if="onlyMatch && !loading && !loadError"
          class="button single-patient"
          type="button"
          @click="linkMatch"
        >
          <strong>关联「{{ onlyMatch.display_name }}」</strong>
          <span v-if="onlyMatch.external_reference"
            >外部编号 {{ onlyMatch.external_reference }}</span
          >
          <small>档案 ID {{ onlyMatch.patient_id }}</small>
        </button>
      </div>
      <div class="current-patient">
        <label :for="selectId">当前患者</label>
        <select
          :id="selectId"
          ref="patientSelect"
          :aria-describedby="selected ? selectId + '-identity' : undefined"
          :value="selected?.patient_id ?? ''"
          :disabled="editing || loading || !!loadError"
          @change="choose"
        >
          <option value="">请选择患者</option>
          <option v-if="pinned" :value="pinned.patient_id">
            已关联 · {{ pinned.display_name }}
          </option>
          <option
            v-for="patient in result?.items ?? []"
            :key="patient.patient_id"
            :value="patient.patient_id"
          >
            {{
              patient.patient_id === selected?.patient_id
                ? '已关联 · ' + patient.display_name
                : patientLabel(patient)
            }}
          </option>
        </select>
        <small v-if="selected" :id="selectId + '-identity'" class="patient-identity">
          <span v-if="selected.external_reference">外部编号 {{ selected.external_reference }}</span>
          <span>档案 ID {{ selected.patient_id }}</span>
        </small>
      </div>
    </div>
    <div v-if="!editing" class="button-row">
      <button
        v-if="multiplePages"
        class="button"
        type="button"
        :disabled="loading || page === 1"
        @click="load(page - 1)"
      >
        <ChevronLeft :size="16" aria-hidden="true" />
        上一页
      </button>
      <span v-if="result" class="muted"
        >{{ keyword ? '「' + keyword + '」 · ' : ''
        }}<template v-if="multiplePages">第 {{ page }} 页 · </template>共
        {{ result.total }} 位</span
      >
      <button
        v-if="multiplePages"
        class="button"
        type="button"
        :disabled="loading || !result || page * result.page_size >= result.total"
        @click="load(page + 1)"
      >
        <ChevronRight :size="16" aria-hidden="true" />
        下一页
      </button>
      <button v-if="!loadError" class="button" type="button" :disabled="loading" @click="load()">
        <RefreshCw :size="16" aria-hidden="true" />刷新患者
      </button>
    </div>
    <p v-if="!editing && loading" role="status">正在读取患者…</p>
    <div v-if="!editing && loadError" role="alert">
      <p>{{ readFailureMessage(loadError) }}</p>
      <button class="button" type="button" @click="load()">
        重试第 {{ requestedPage }} 页患者
      </button>
    </div>
    <p v-else-if="!loading && result?.total === 0" role="status">
      {{ keyword ? '没有找到符合条件的患者。' : '暂无可关联的患者。'
      }}{{ selected ? '当前关联已保留。' : '' }}
    </p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <details>
      <summary>新建患者</summary>
      <form class="patient-form" @submit.prevent="save()">
        <label
          >显示名称<input
            v-model="name"
            required
            maxlength="120"
            :disabled="!writable"
            autocomplete="off"
        /></label>
        <label
          >外部编号（选填）<input
            v-model="reference"
            maxlength="120"
            :disabled="!writable"
            autocomplete="off"
        /></label>
        <button class="button" :disabled="!writable || loading || !name.trim()" type="submit">
          <UserPlus :size="16" aria-hidden="true" />
          创建并选择
        </button>
      </form>
    </details>
  </fieldset>
  <p v-if="create.error.value" role="alert">{{ create.error.value.message }}</p>
  <button
    v-if="create.uncertain.value"
    class="button"
    type="button"
    :disabled="!writable || create.busy.value || disabled"
    @click="save(true)"
  >
    重试原创建请求
  </button>
</template>

<style scoped>
.patient-picker {
  display: grid;
  gap: var(--space-3);
  border: 0;
  padding: 0;
  min-width: 0;
  overflow-wrap: anywhere;
}

legend {
  font-weight: 600;
  margin-bottom: var(--space-2);
  padding: 0;
}

.patient-fields {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-4);
  align-items: start;
}

@container (width >= 552px) {
  .patient-fields {
    grid-template-columns: minmax(322px, 1fr) minmax(0, 1fr);
  }
}

.patient-finder {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
}

@container (width >= 460px) {
  .patient-picker:not(:has(details[open], p, [role='alert'])) {
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
  }

  .patient-fields {
    grid-column: 1 / -1;
  }
}

.patient-form {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: var(--space-3);
  padding-block: var(--space-3);
}

.single-patient {
  display: grid;
  justify-items: start;
  justify-self: start;
  gap: var(--space-1);
  max-width: 100%;
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
}

.single-patient small {
  color: var(--text-secondary);
  font-weight: 400;
}

.patient-identity {
  display: flex;
  flex-wrap: wrap;
  column-gap: var(--space-3);
  font-size: 13px;
  color: var(--text-secondary);
}

.current-patient,
label {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
  font-size: 14px;
}

input,
select {
  min-height: 44px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: var(--space-2);
  background: var(--surface);
  color: var(--text-primary);
  min-width: 0;
  max-width: 100%;
}

summary {
  color: var(--accent);
  min-height: 44px;
  cursor: pointer;
  padding-block: var(--space-2);
}
</style>
