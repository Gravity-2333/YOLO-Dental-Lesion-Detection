<script setup lang="ts">
import { RefreshCw, Save } from '@lucide/vue'
import { computed, nextTick, onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { asApiFailure, readFailureMessage } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
import { useWriteCommand } from '@/shared/api/useWriteCommand'
import AdvicePreferencesFields from './AdvicePreferencesFields.vue'
import ChatPreferencesFields from './ChatPreferencesFields.vue'
import {
  createSettingsApi,
  copySettings,
  reapplySettings,
  settingsKey,
  settingsValidationHint,
  type SettingsDetail,
  type SettingsValues,
} from './settingsApi'

const props = defineProps<{
  client: Pick<ApiClient, 'request'>
  writable: boolean
  generation: number
  loadModels: (signal?: AbortSignal) => Promise<components['schemas']['ModelCatalog']>
}>()
const api = createSettingsApi(props.client)
const command = useWriteCommand(api.update)
const scope = createRequestScope()
const current = shallowRef<SettingsDetail | null>(null)
const form = ref<SettingsValues | null>(null)
const incoming = shallowRef<SettingsDetail | null>(null)
const conflictPanel = ref<HTMLElement | null>(null)
const savePanel = ref<HTMLElement | null>(null)
const catalog = shallowRef<components['schemas']['ModelCatalog'] | null>(null)
const loading = ref(false),
  error = ref(''),
  needsRead = ref(true),
  saved = ref(false)
const disabled = computed(
  () =>
    loading.value || command.locked.value || needsRead.value || !!incoming.value || !props.writable,
)
const formKey = computed(() => form.value && settingsKey(form.value))
const modified = computed(() => !!current.value && formKey.value !== settingsKey(current.value))
const missing = computed(
  () =>
    form.value?.detection.model_ids.filter(
      (id) => !catalog.value?.items.some((item) => item.model_id === id),
    ) ?? [],
)
const validationHint = computed(() => (form.value ? settingsValidationHint(form.value) : ''))
function applyReadback(latest: SettingsDetail) {
  const key = settingsKey(latest)
  const matchesEdits = modified.value && key === formKey.value
  const confirmsSave =
    saved.value && current.value?.revision === latest.revision && key === formKey.value
  if (current.value && modified.value && !matchesEdits && key !== settingsKey(current.value)) {
    incoming.value = latest
    saved.value = false
    return
  }
  if (!modified.value || matchesEdits) form.value = copySettings(latest)
  current.value = latest
  incoming.value = null
  saved.value = matchesEdits || confirmsSave
}
async function load() {
  if (loading.value || command.locked.value) return
  const ticket = scope.begin()
  loading.value = true
  error.value = ''
  try {
    const [latest, models] = ticket.accept(
      await Promise.all([api.detail(ticket.signal), props.loadModels(ticket.signal)]),
    )
    applyReadback(latest)
    catalog.value = models
    needsRead.value = false
    command.error.value = null
    if (incoming.value) {
      await nextTick()
      if (ticket.isCurrent()) conflictPanel.value?.focus()
    }
  } catch (cause) {
    if (ticket.isCurrent()) {
      error.value = readFailureMessage(asApiFailure(cause))
      incoming.value = null
      needsRead.value = true
    }
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
async function resolveIncoming(keepEdits: boolean) {
  if (!incoming.value || !current.value || !form.value || loading.value || needsRead.value) return
  form.value = keepEdits
    ? reapplySettings(current.value, form.value, incoming.value)
    : copySettings(incoming.value)
  current.value = incoming.value
  incoming.value = null
  await nextTick()
  savePanel.value?.focus()
}
function discardEdits() {
  if (
    current.value &&
    !disabled.value &&
    modified.value &&
    window.confirm('确定撤销本页未保存的偏好修改吗？')
  )
    form.value = copySettings(current.value)
}
async function accepted(result: SettingsDetail | null) {
  if (!result) {
    if (!command.uncertain.value) needsRead.value = true
    return
  }
  if (current.value && result.revision < current.value.revision) {
    needsRead.value = true
    error.value = '返回版本早于页面已知版本，请重新读取。'
    return
  }
  current.value = result
  form.value = copySettings(result)
  saved.value = true
  if (needsRead.value) await load()
}
async function save() {
  if (disabled.value || !modified.value || validationHint.value || !form.value || !current.value)
    return
  saved.value = false
  await accepted(
    await command.execute({
      expected_revision: current.value.revision,
      ...copySettings(form.value),
    }),
  )
}
async function retry() {
  if (props.writable && command.uncertain.value) await accepted(await command.retry())
}
function toggleCompare(event: Event) {
  const input = event.target
  if (!(input instanceof HTMLInputElement) || !form.value || disabled.value) return
  const { detection, viewing } = form.value
  const enabled = input.checked
  if (
    !enabled &&
    detection.model_ids.length > 1 &&
    !window.confirm(
      `关闭对比将只保留当前主模型 ${detection.model_ids[0]}。保存后生效，历史双模型结果不变。`,
    )
  ) {
    input.checked = viewing.enable_compare
    return
  }
  viewing.enable_compare = enabled
  if (!enabled) detection.model_ids = detection.model_ids.slice(0, 1)
}
watch(
  () => props.generation,
  () => {
    scope.dispose()
    loading.value = false
    needsRead.value = true
    incoming.value = null
    saved.value = false
  },
)
watch(
  () => modified.value || command.locked.value,
  (pending, _, onCleanup) => {
    if (!pending) return
    function warnUnload(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warnUnload)
    onCleanup(() => window.removeEventListener('beforeunload', warnUnload))
  },
  { flush: 'sync' },
)
onBeforeRouteLeave(
  () =>
    !command.locked.value &&
    (!modified.value || window.confirm('偏好修改尚未保存。确定放弃本页修改并离开吗？')),
)
onBeforeRouteUpdate(() => !command.locked.value)
onMounted(load)
onScopeDispose(scope.dispose)
</script>
<template>
  <section class="panel detection-preferences" aria-label="工作区偏好">
    <div class="preferences-heading">
      <h2>工作区偏好</h2>
      <button
        class="button"
        type="button"
        :disabled="loading || command.locked.value"
        @click="load"
      >
        <RefreshCw :size="16" aria-hidden="true" />
        重新读取偏好
      </button>
    </div>
    <p>保存后可在工作台应用偏好，也可重新打开工作台。已提交的任务仍用原参数。</p>
    <p v-if="loading" role="status">正在读取偏好和模型…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="needsRead && !loading && form">请读取当前版本后再修改或保存。本页输入已保留。</p>
    <p v-if="!writable">当前为只读，请先获取编辑权限。</p>
    <form v-if="form" @submit.prevent="save">
      <fieldset :disabled="disabled">
        <legend>默认检测参数</legend>
        <label
          ><input
            id="compare-preference"
            type="checkbox"
            :checked="form.viewing.enable_compare"
            @change="toggleCompare"
          />允许同时对比两个模型</label
        >
        <label v-for="model in catalog?.items ?? []" :key="model.model_id">
          <input
            v-model="form.detection.model_ids"
            type="checkbox"
            :value="model.model_id"
            :disabled="
              !form.detection.model_ids.includes(model.model_id) &&
              (!model.available ||
                form.detection.model_ids.length >= (form.viewing.enable_compare ? 2 : 1))
            "
          />
          {{ model.display_name }}{{ model.available ? '' : '（当前不可用）' }}
        </label>
        <label v-for="id in missing" :key="id"
          ><input v-model="form.detection.model_ids" type="checkbox" :value="id" />已保存模型
          {{ id }}（当前未登记）</label
        >
        <p v-if="form.viewing.enable_compare">请选择一个或两个模型。</p>
        <p v-else>已关闭模型对比。请先取消当前选择，再改选其他模型。</p>
        <p v-if="missing.length">已保存的模型未登记。请改选可用模型，或在主机上检查模型。</p>
        <label
          >运行设备<select v-model="form.detection.device">
            <option value="cpu">CPU</option>
            <option value="auto">自动选择</option>
            <option value="cuda">NVIDIA GPU</option>
          </select></label
        >
        <label
          >置信度阈值<input
            v-model.number="form.detection.conf"
            type="number"
            min="0.01"
            max="0.99"
            step="any"
        /></label>
        <label
          >IoU 阈值<input
            v-model.number="form.detection.iou"
            type="number"
            min="0.01"
            max="0.99"
            step="any"
        /></label>
        <label
          ><input v-model="form.detection.use_clahe" type="checkbox" />低对比度增强（CLAHE）</label
        >
        <label
          ><input
            id="case-autosave-preference"
            v-model="form.detection.auto_save"
            type="checkbox"
          />自动保存完整病例</label
        >
        <label
          ><input
            id="magnifier-preference"
            v-model="form.viewing.magnifier_enabled"
            type="checkbox"
          />默认开启悬浮放大镜</label
        >
        <label
          ><input
            id="summary-preference"
            v-model="form.viewing.show_summary"
            type="checkbox"
          />默认显示已保存任务的参数摘要</label
        >
        <p>阅片时的临时调整不会改动偏好。</p>
        <AdvicePreferencesFields v-model:value="form.advice" />
        <ChatPreferencesFields v-model:value="form.chat" />
      </fieldset>
      <div
        ref="savePanel"
        class="preference-save"
        role="group"
        aria-label="保存偏好与版本状态"
        tabindex="-1"
      >
        <div
          v-if="incoming"
          ref="conflictPanel"
          class="preference-conflict"
          role="group"
          aria-labelledby="settings-version-conflict"
          tabindex="-1"
        >
          <h3 id="settings-version-conflict">工作区偏好已更新到版本 {{ incoming.revision }}</h3>
          <p>保留修改会将你改过的选项带入新版本。同一项以本页输入为准，核对后再保存。</p>
          <div class="button-row">
            <button
              class="button button-primary"
              type="button"
              :disabled="loading"
              @click="resolveIncoming(true)"
            >
              保留本页修改
            </button>
            <button
              class="button"
              type="button"
              :disabled="loading"
              @click="resolveIncoming(false)"
            >
              放弃本页修改并载入
            </button>
          </div>
        </div>
        <p v-if="command.error.value" role="alert">{{ command.error.value.message }}</p>
        <p v-if="command.busy.value" role="status">正在保存偏好…</p>
        <p v-else-if="command.uncertain.value" role="alert">
          保存结果尚未确认，请留在此页，暂时不要修改设置。{{
            writable ? '请重试原偏好保存。' : '请先确认连接和编辑权限，再重试原偏好保存。'
          }}
        </p>
        <p v-else-if="loading" role="status">正在核对工作区版本…</p>
        <p v-else-if="needsRead && !incoming" role="status">
          {{ saved && !modified ? `版本 ${current?.revision} 的保存已确认。` : '本页输入已保留。'
          }}{{ error || '需要重新核对工作区版本。' }}
        </p>
        <p v-else-if="!incoming && modified" role="status">
          有未保存的偏好修改。{{ validationHint }}
        </p>
        <p v-else-if="!incoming && saved" role="status">
          偏好已保存 · 版本 {{ current?.revision }}
        </p>
        <p v-else-if="!incoming" role="status">已载入工作区偏好 · 版本 {{ current?.revision }}</p>
        <div v-show="!incoming" class="button-row">
          <button
            class="button button-primary"
            type="submit"
            :disabled="disabled || !modified || !!validationHint"
          >
            <Save :size="16" aria-hidden="true" />保存偏好
          </button>
          <button
            v-if="command.uncertain.value"
            class="button"
            type="button"
            :disabled="!writable || command.busy.value"
            @click="retry"
          >
            重试原偏好保存
          </button>
          <button
            v-else-if="needsRead"
            class="button"
            type="button"
            :disabled="loading || command.locked.value"
            @click="load"
          >
            重新核对当前版本
          </button>
          <button
            v-else-if="modified && !incoming"
            class="button"
            type="button"
            :disabled="disabled"
            @click="discardEdits"
          >
            撤销本页修改
          </button>
        </div>
      </div>
    </form>
  </section>
</template>
<style>
.detection-preferences {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4);
}

.preferences-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.preferences-heading h2 {
  font-size: 18px;
}

.detection-preferences fieldset {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

.detection-preferences legend {
  width: 100%;
  padding: var(--space-3) 0 var(--space-2);
  margin-bottom: var(--space-2);
  border-top: 1px solid var(--border);
  font-weight: 600;
}

.detection-preferences label {
  display: grid;
  gap: var(--space-2);
}

.detection-preferences label:has(input[type='checkbox']) {
  display: flex;
  align-items: center;
  min-height: 44px;
}

.detection-preferences input[type='checkbox'] {
  flex: none;
  width: 18px;
  height: 18px;
  accent-color: var(--accent);
}

.detection-preferences input[type='number'],
.detection-preferences select,
.detection-preferences textarea {
  width: 100%;
  min-width: 0;
  min-height: 44px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text-primary);
  font: inherit;
}

.detection-preferences textarea {
  resize: vertical;
}

.detection-preferences p {
  font-size: 14px;
  color: var(--text-secondary);
  overflow-wrap: anywhere;
}

.preference-save,
.preference-conflict {
  display: grid;
  gap: var(--space-3);
}

.preference-save {
  margin-top: var(--space-3);
  padding: var(--space-4);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}

.preference-save:has(.preference-conflict) {
  border-color: var(--notice-border);
  background: var(--notice-bg);
}

.preference-conflict h3 {
  margin: 0;
  font-size: 1rem;
}
</style>
