<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import {
  ArrowRightLeft,
  CircleAlert,
  LockKeyhole,
  LockKeyholeOpen,
  RefreshCw,
  X,
} from '@lucide/vue'
import {
  DialogRoot,
  DialogTrigger,
  DialogPortal,
  DialogOverlay,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogClose,
} from 'reka-ui'
import { useSessionStore } from './sessionStore'

const session = useSessionStore()
const takeoverOpen = ref(false)
const releaseButton = ref<HTMLButtonElement | null>(null)
const waiting = computed(() => session.state.pending !== null)
const ready = computed(
  () => session.state.connection === 'ready' && session.state.compatible === true,
)
async function acquire() {
  try {
    await session.acquire()
  } catch {
    /* Error comes from controller state. */
  }
}
async function release() {
  try {
    await session.release()
  } catch {
    /* No false success on a failed release. */
  }
}
async function reconnect() {
  try {
    await session.initialize()
  } catch {
    /* State remains unconfirmed. */
  }
}
async function takeover() {
  try {
    await session.takeover(true)
    takeoverOpen.value = false
    await nextTick()
    releaseButton.value?.focus()
  } catch {
    /* Keep confirmation open so the error stays visible. */
  }
}
function reload() {
  window.location.reload()
}
</script>

<template>
  <section
    id="session-permissions"
    class="session-permissions"
    aria-label="会话与编辑权限"
    tabindex="-1"
  >
    <p v-if="!ready" class="permissions-description">
      {{
        session.state.compatible === false
          ? '页面与主机版本不一致，请重新加载页面。'
          : '暂时无法确认编辑权限，请重新连接。'
      }}
    </p>
    <div v-if="session.state.error" class="permissions-error" role="alert">
      <CircleAlert :size="17" aria-hidden="true" /><span>{{ session.state.error.message }}</span>
    </div>
    <div class="button-row">
      <button
        v-if="session.state.compatible === false"
        class="button"
        type="button"
        @click="reload"
      >
        <RefreshCw :size="16" aria-hidden="true" />重新加载页面
      </button>
      <button
        v-else-if="!ready"
        class="button"
        type="button"
        :disabled="waiting"
        @click="reconnect"
      >
        <RefreshCw :size="16" aria-hidden="true" />重新确认会话
      </button>
      <button
        v-else-if="session.canWrite"
        ref="releaseButton"
        class="button"
        type="button"
        :disabled="waiting"
        @click="release"
      >
        <LockKeyhole :size="16" aria-hidden="true" />释放编辑权限
      </button>
      <template v-else>
        <button class="button" type="button" :disabled="waiting" @click="acquire">
          <LockKeyholeOpen :size="16" aria-hidden="true" />获取编辑权限
        </button>
        <DialogRoot v-model:open="takeoverOpen"
          ><DialogTrigger as-child
            ><button class="button" type="button" :disabled="waiting">
              <ArrowRightLeft :size="16" aria-hidden="true" />接管编辑
            </button></DialogTrigger
          ><DialogPortal
            ><DialogOverlay class="modal-overlay" /><DialogContent class="preview-dialog"
              ><div class="drawer-heading">
                <DialogTitle>确认接管编辑权限</DialogTitle
                ><DialogClose class="icon-button" aria-label="关闭接管说明"
                  ><X :size="20" aria-hidden="true"
                /></DialogClose>
              </div>
              <DialogDescription class="dialog-description"
                >接管后，其他标签页和设备将转为只读。后台任务会继续运行，未同步的内容不会自动合并。确认接管吗？</DialogDescription
              >
              <p v-if="session.state.error" class="muted" role="alert">
                {{ session.state.error.message }}
              </p>
              <div class="button-row">
                <DialogClose class="button" :disabled="waiting">取消</DialogClose
                ><button
                  class="button button-primary"
                  type="button"
                  :disabled="waiting"
                  @click="takeover"
                >
                  {{ waiting ? '正在确认…' : '确认接管' }}
                </button>
              </div></DialogContent
            ></DialogPortal
          ></DialogRoot
        >
      </template>
    </div>
  </section>
</template>

<style scoped>
.session-permissions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  min-width: 0;
  font-size: 14px;
  overflow-wrap: anywhere;
}

.permissions-description {
  color: var(--text-secondary);
}

.permissions-error {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-3);
  background: var(--notice-bg);
  border-radius: var(--radius-md);
  color: var(--notice-text);
}

.permissions-error svg {
  flex: none;
  margin-top: var(--space-1);
}

@media (width <= 600px) {
  .session-permissions {
    order: 1;
    flex-basis: 100%;
  }

  .button-row {
    width: 100%;
  }

  .button {
    flex: 1 auto;
    padding-inline: var(--space-2);
  }
}
</style>
