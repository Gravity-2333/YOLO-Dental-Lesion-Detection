<script setup lang="ts">
import { ListFilter, RefreshCw, RotateCcw, Undo2 } from '@lucide/vue'
import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
import type { createCasesApi, CaseFilterOptions, CaseFilters, CaseSearch } from './casesApi'

const props = defineProps<{
  api: Pick<ReturnType<typeof createCasesApi>, 'filterOptions'>
  disabled: boolean
  applied: CaseSearch
  generation?: number
}>()
const emit = defineEmits<{ search: [value: CaseSearch] }>()
const keywordField = ref<HTMLInputElement | null>(null)
const keyword = ref(props.applied.keyword)
const category = ref<CaseFilters['category']>(props.applied.filters.category)
const attention = ref<CaseFilters['attention']>(props.applied.filters.attention)
const dateFrom = ref(props.applied.filters.date_from ?? ''),
  dateTo = ref(props.applied.filters.date_to ?? '')
const options = shallowRef<CaseFilterOptions | null>(null)
const error = shallowRef<ApiFailure | null>(null)
const loading = ref(false)
const scope = createRequestScope()
const valid = computed(() => !dateFrom.value || !dateTo.value || dateFrom.value <= dateTo.value)
const draft = computed<CaseSearch>(() => ({
  keyword: keyword.value.trim(),
  filters: {
    category: category.value,
    attention: attention.value,
    date_from: dateFrom.value || undefined,
    date_to: dateTo.value || undefined,
  },
}))
const filterKeys = ['category', 'attention', 'date_from', 'date_to'] as const
const pending = computed(
  () =>
    draft.value.keyword !== props.applied.keyword ||
    filterKeys.some((key) => draft.value.filters[key] !== props.applied.filters[key]),
)
const appliedLabels = computed(() => {
  const { keyword: term, filters } = props.applied
  const labels = []
  if (term) labels.push(`关键词「${term}」`)
  if (filters.category) {
    const choice = options.value?.categories.find((item) => item.value === filters.category)
    labels.push(`类别 ${choice?.label ?? filters.category}`)
  }
  if (filters.attention) {
    const choice = options.value?.attention_levels.find((item) => item.value === filters.attention)
    labels.push(`关注等级 ${choice?.label ?? filters.attention}`)
  }
  if (filters.date_from && filters.date_to) {
    labels.push(
      filters.date_from === filters.date_to
        ? `保存日 ${filters.date_from}`
        : `保存日 ${filters.date_from} 至 ${filters.date_to}`,
    )
  } else if (filters.date_from) labels.push(`保存日自 ${filters.date_from} 起`)
  else if (filters.date_to) labels.push(`保存日截至 ${filters.date_to}`)
  return labels
})
const canClear = computed(
  () =>
    appliedLabels.value.length > 0 ||
    !!(keyword.value || category.value || attention.value || dateFrom.value || dateTo.value),
)
async function load() {
  const ticket = scope.begin()
  error.value = null
  loading.value = true
  try {
    options.value = ticket.accept(await props.api.filterOptions(ticket.signal))
  } catch (cause) {
    if (ticket.isCurrent()) error.value = asApiFailure(cause)
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
function submit() {
  if (props.disabled || !valid.value) return
  keyword.value = draft.value.keyword
  emit('search', draft.value)
}
function focusKeyword() {
  keywordField.value?.focus({ preventScroll: true })
  keywordField.value?.form?.scrollIntoView?.({ block: 'start' })
}
defineExpose({ focusKeyword })
function resetDraft(value: CaseSearch) {
  keyword.value = value.keyword
  category.value = value.filters.category
  attention.value = value.filters.attention
  dateFrom.value = value.filters.date_from ?? ''
  dateTo.value = value.filters.date_to ?? ''
  keywordField.value?.focus()
}
function clearFilters() {
  if (props.disabled) return
  resetDraft({ keyword: '', filters: {} })
  if (appliedLabels.value.length) submit()
}
watch(
  () => props.generation,
  () => void load(),
  { immediate: true },
)
onScopeDispose(() => scope.dispose())
</script>

<template>
  <form class="case-search" role="search" aria-label="病例筛选" @submit.prevent="submit">
    <fieldset :disabled="disabled">
      <legend class="sr-only">搜索与筛选</legend>
      <div class="filter-fields">
        <label class="field"
          ><span>搜索患者、病例或结果</span
          ><input
            ref="keywordField"
            v-model="keyword"
            type="search"
            maxlength="200"
            placeholder="也可搜索影像名称或备注"
        /></label>
        <label class="field"
          ><span>类别</span
          ><select v-model="category" :disabled="!options || loading">
            <option :value="undefined">全部类别</option>
            <option
              v-for="choice in options?.categories ?? []"
              :key="choice.value"
              :value="choice.value"
            >
              {{ choice.label }}
            </option>
          </select></label
        >
        <label class="field"
          ><span>关注等级</span
          ><select v-model="attention" :disabled="!options || loading">
            <option :value="undefined">全部等级</option>
            <option
              v-for="choice in options?.attention_levels ?? []"
              :key="choice.value"
              :value="choice.value"
            >
              {{ choice.label }}
            </option>
          </select></label
        >
        <label class="field"
          ><span>开始日期</span><input v-model="dateFrom" type="date" :max="dateTo || undefined"
        /></label>
        <label class="field"
          ><span>结束日期</span><input v-model="dateTo" type="date" :min="dateFrom || undefined"
        /></label>
      </div>
      <p class="muted">
        日期含首尾两天。影像按 UTC
        保存日期筛选，旧摘要按原保存日期筛选。不限日期时才显示日期不明的病例。
        关注等级取自原始模型分数，人工新增框没有分数。
      </p>
      <p v-if="loading" role="status">正在读取筛选选项…</p>
      <p v-if="error" role="alert">
        {{ error.message }}
        <button class="button" type="button" @click="load">
          <RefreshCw :size="16" aria-hidden="true" />重新读取筛选选项
        </button>
      </p>
      <p v-if="!valid" role="alert">开始日期不能晚于结束日期。</p>
      <div class="button-row">
        <button class="button button-primary" type="submit" :disabled="!valid">
          <ListFilter :size="16" aria-hidden="true" />应用筛选
        </button>
        <button class="button" type="button" :disabled="!canClear" @click="clearFilters">
          <RotateCcw :size="16" aria-hidden="true" />清空筛选
        </button>
        <button
          v-if="pending && appliedLabels.length"
          class="button"
          type="button"
          @click="resetDraft(applied)"
        >
          <Undo2 :size="16" aria-hidden="true" />还原已应用条件
        </button>
      </div>
    </fieldset>
    <div
      v-if="appliedLabels.length"
      class="applied-filters"
      role="group"
      aria-label="已应用的病例筛选"
    >
      <strong>已应用条件</strong>
      <ul>
        <li v-for="label in appliedLabels" :key="label">{{ label }}</li>
      </ul>
    </div>
    <p v-if="pending" class="pending-filters" role="status">筛选条件有修改，应用后更新列表。</p>
  </form>
</template>

<style scoped>
.case-search {
  padding: var(--space-4) var(--space-5);
}

.case-search fieldset {
  border: 0;
  padding: 0;
  margin: 0;
  min-width: 0;
}

.filter-fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr));
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}

.button-row,
.applied-filters {
  margin-top: var(--space-3);
}

.applied-filters,
.applied-filters ul {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
  min-width: 0;
}

.applied-filters {
  border-top: 1px solid var(--border);
  padding-top: var(--space-3);
  font-size: 14px;
}

.applied-filters ul {
  list-style: none;
  padding: 0;
  margin: 0;
}

.applied-filters li {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-md);
  background: var(--surface-muted);
  overflow-wrap: anywhere;
}

.pending-filters {
  margin-top: var(--space-2);
  color: var(--notice-text);
  font-size: 14px;
}
</style>
