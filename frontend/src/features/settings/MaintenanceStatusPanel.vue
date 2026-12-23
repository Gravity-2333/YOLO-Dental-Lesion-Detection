<script setup lang="ts">
import { RefreshCw } from '@lucide/vue'
import { onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import type { ApiClient } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { asApiFailure } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
import { createMaintenanceApi } from './maintenanceApi'

const props = defineProps<{ client: Pick<ApiClient, 'request'>; generation: number }>()
const api = createMaintenanceApi(props.client)
const scope = createRequestScope()
const status = shallowRef<components['schemas']['MaintenanceStatus'] | null>(null)
const loading = ref(false),
  error = ref('')
async function load() {
  const ticket = scope.begin()
  loading.value = true
  status.value = null
  error.value = ''
  try {
    status.value = ticket.accept(await api.status(ticket.signal))
  } catch (cause) {
    if (ticket.isCurrent()) error.value = asApiFailure(cause).message
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
watch(
  () => props.generation,
  () => {
    scope.dispose()
    status.value = null
    loading.value = false
    error.value = ''
  },
)
onMounted(load)
onScopeDispose(() => scope.dispose())
</script>
<template>
  <section aria-label="当前主机维护状态" class="maintenance-status">
    <div class="status-heading">
      <h3>主机状态</h3>
      <button class="button" type="button" :disabled="loading" @click="load">
        <RefreshCw :size="16" aria-hidden="true" />刷新维护状态
      </button>
    </div>
    <p v-if="loading" role="status">正在读取主机状态…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="status">
      <p v-if="status.maintenance_active" role="status">
        主机正在维护，暂不能提交检测、草稿或其他修改。
      </p>
      <p v-if="status.restart_required" role="alert">
        主机配置或工作区已更新。请在主机上重启应用，再修改或保存。
      </p>
      <p v-else>无需重启应用。</p>
      <p v-if="status.active_operations">正在执行 {{ status.active_operations }} 项后台操作。</p>
      <p v-else>没有正在执行的后台操作。</p>
      <p class="muted">不含排队中的任务。备份或恢复前，主机会再次检查任务状态。</p>
    </template>
    <p v-else-if="!loading && !error">状态尚未读取，请刷新确认。</p>
  </section>
</template>
<style scoped>
.maintenance-status {
  display: grid;
  gap: var(--space-3);
}

.status-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.status-heading h3 {
  font-size: 16px;
}
</style>
