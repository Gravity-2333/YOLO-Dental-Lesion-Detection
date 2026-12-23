<script setup lang="ts">
import { Archive, ArchiveRestore, RotateCcw, Save } from '@lucide/vue'
import { computed, nextTick, onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import type { CasesApi, Patient } from './casesApi'
import type { components } from '@/shared/api/generated/schema'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
const props = defineProps<{
  api: CasesApi
  patientId: string
  writable: boolean
  disabled: boolean
}>()
const emit = defineEmits<{ lock: [value: boolean]; updated: [patient: Patient] }>()
const current = shallowRef<Patient | null>(null)
const nameInput = ref<HTMLInputElement | null>(null)
const refreshButton = ref<HTMLButtonElement | null>(null)
const name = ref(''),
  reference = ref(''),
  notes = ref('')
const loading = ref(false),
  stale = ref(false)
const notice = ref('')
const error = shallowRef<ApiFailure | null>(null)
const controller = new AbortController()
type Command =
  | { action: 'update'; body: components['schemas']['PatientUpdateRequest'] }
  | { action: 'archive'; body: components['schemas']['PatientArchiveRequest'] }
const command = useWriteCommand((request: Command, key: string, signal: AbortSignal) =>
  request.action === 'update'
    ? props.api.updatePatient(props.patientId, request.body, key, signal)
    : props.api.archivePatient(props.patientId, request.body, key, signal),
)
const dirty = computed(
  () =>
    current.value !== null &&
    (name.value.trim() !== current.value.display_name.trim() ||
      reference.value.trim() !== current.value.external_reference.trim() ||
      notes.value.trim() !== current.value.notes.trim()),
)
const locked = computed(() => loading.value || command.locked.value || dirty.value)
const editsDisabled = computed(
  () => !props.writable || props.disabled || loading.value || command.locked.value || stale.value,
)
watch(locked, (value) => emit('lock', value), { flush: 'sync' })
function fillFields(value: Patient) {
  name.value = value.display_name
  reference.value = value.external_reference
  notes.value = value.notes
}
function accept(value: Patient) {
  current.value = value
  fillFields(value)
  stale.value = false
  command.error.value = null
  emit('updated', value)
}
async function discard() {
  if (!current.value || !dirty.value || props.disabled || loading.value || command.locked.value)
    return
  if (!window.confirm('撤销本次对患者资料的修改？')) return
  fillFields(current.value)
  if (!stale.value) command.error.value = null
  notice.value = '已撤销本次资料修改。'
  await nextTick()
  const target = editsDisabled.value ? refreshButton.value : nameInput.value
  target?.focus({ preventScroll: true })
}
async function refresh() {
  if (loading.value || command.locked.value || props.disabled) return
  if (dirty.value && !window.confirm('重新读取将放弃尚未保存的患者资料修改，是否继续？')) return
  loading.value = true
  error.value = null
  notice.value = ''
  try {
    const value = await props.api.patient(props.patientId, controller.signal)
    if (!controller.signal.aborted) accept(value)
  } catch (cause) {
    if (!controller.signal.aborted) error.value = asApiFailure(cause)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}
async function send(action: 'update' | 'archive', retry = false) {
  if (!props.writable || props.disabled || loading.value || command.busy.value || !current.value)
    return
  if (!retry && (stale.value || command.locked.value)) return
  if (!retry && action === 'update' && (!dirty.value || !name.value.trim())) return
  if (
    !retry &&
    action === 'archive' &&
    (dirty.value ||
      !window.confirm(
        current.value.archived
          ? '恢复此患者？'
          : '归档此患者？已有病例仍保留可读，归档后不能提交新检测任务。',
      ))
  )
    return
  error.value = null
  notice.value = ''
  const wasArchived = current.value.archived
  const result = retry
    ? await command.retry()
    : await command.execute(
        action === 'update'
          ? {
              action,
              body: {
                display_name: name.value.trim(),
                external_reference: reference.value.trim(),
                notes: notes.value.trim(),
                expected_updated_at: current.value.updated_at,
              },
            }
          : {
              action,
              body: {
                archived: !current.value.archived,
                expected_updated_at: current.value.updated_at,
              },
            },
      )
  if (result) {
    accept(result)
    notice.value =
      result.archived === wasArchived
        ? '患者资料已保存。'
        : result.archived
          ? '患者已归档。'
          : '患者已恢复。'
  } else if (
    !command.uncertain.value &&
    (command.error.value?.code === 'revision_conflict' ||
      command.error.value?.code === 'resource_not_found')
  ) {
    stale.value = true
  }
}
onMounted(() => void refresh())
onScopeDispose(() => controller.abort())
</script>
<template>
  <section class="patient-editor" aria-label="患者资料" :aria-busy="loading || command.busy.value">
    <h3>患者资料</h3>
    <p v-if="loading" role="status">正在读取最新资料…</p>
    <p v-if="current">{{ current.archived ? '已归档' : '正常' }} · {{ current.patient_id }}</p>
    <form v-if="current" @input="notice = ''" @submit.prevent="send('update')">
      <fieldset :disabled="editsDisabled">
        <label
          >显示名称<input
            ref="nameInput"
            v-model="name"
            required
            maxlength="120"
            autocomplete="off"
        /></label>
        <label>外部编号<input v-model="reference" maxlength="120" autocomplete="off" /></label>
        <label class="notes-field"
          >备注<textarea v-model="notes" maxlength="4000" rows="3" />
        </label>
      </fieldset>
      <div class="button-row">
        <button
          class="button button-primary"
          type="submit"
          :disabled="editsDisabled || !dirty || !name.trim()"
        >
          <Save :size="16" aria-hidden="true" />
          保存患者资料
        </button>
        <button
          v-if="dirty"
          class="button"
          type="button"
          :disabled="disabled || loading || command.locked.value"
          @click="discard"
        >
          <RotateCcw :size="16" aria-hidden="true" />撤销资料修改
        </button>
        <button
          class="button"
          type="button"
          :disabled="editsDisabled || dirty"
          @click="send('archive')"
        >
          <component
            :is="current.archived ? ArchiveRestore : Archive"
            :size="16"
            aria-hidden="true"
          />
          {{ current.archived ? '恢复患者' : '归档患者' }}
        </button>
      </div>
    </form>
    <p v-if="error" role="alert">{{ error.message }}</p>
    <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
    <p v-if="dirty && !stale && !command.uncertain.value" class="muted">患者资料有未保存的修改。</p>
    <p v-if="stale" class="muted">重新读取最新患者资料后可继续编辑。</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <button
      ref="refreshButton"
      class="button"
      type="button"
      :disabled="disabled || loading || command.locked.value"
      @click="refresh"
    >
      重新读取患者资料
    </button>
    <button
      v-if="command.uncertain.value"
      class="button"
      type="button"
      :disabled="!writable || disabled || command.busy.value"
      @click="send('update', true)"
    >
      重试原患者操作
    </button>
    <p v-if="command.uncertain.value" role="alert">
      操作结果尚未确认。请重试，之前填写的内容已保留。
    </p>
    <p v-if="!writable" class="muted">当前仅可查看，修改需要编辑权限。</p>
  </section>
</template>
<style scoped>
.patient-editor {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-5);
  overflow-wrap: anywhere;
}

form,
fieldset {
  display: grid;
  gap: var(--space-3);
}

fieldset {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  border: 0;
  padding: 0;
  min-width: 0;
}

.notes-field {
  grid-column: 1 / -1;
}

.patient-editor > .button {
  justify-self: start;
}

label {
  display: grid;
  gap: var(--space-1);
}

input,
textarea {
  width: 100%;
  min-width: 0;
  padding: var(--space-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text-primary);
}

@media (width <= 760px) {
  fieldset {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
