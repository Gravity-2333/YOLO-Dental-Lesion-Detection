<script setup lang="ts">
import { computed, ref } from 'vue'
import { CircleAlert, RefreshCw } from '@lucide/vue'
import { useSessionStore } from './sessionStore'

const session = useSessionStore()
const password = ref('')
const waiting = computed(() => session.state.pending !== null)
const canLogin = computed(() => session.state.phase === 'signed-out')

async function submit() {
  if (waiting.value || !password.value) return
  const submitted = password.value
  password.value = ''
  try {
    await session.auth.login(submitted)
  } catch {
    /* Controller renders the safe error; never log credentials. */
  }
}
async function reconnect() {
  if (waiting.value) return
  try {
    await session.initialize()
  } catch {
    /* Displayed through the session state. */
  }
}
</script>

<template>
  <main class="session-entry">
    <div class="entry-layout">
      <img
        v-if="canLogin"
        class="entry-plate"
        src="../../assets/dental-plate.webp"
        width="840"
        height="560"
        alt=""
      />
      <section class="entry-card" aria-labelledby="session-title" :aria-busy="waiting">
        <h1 id="session-title">牙片工作区</h1>
        <p class="entry-description">
          {{ canLogin ? '请输入主机设置的访问密码。' : '登录后才能查看病例。' }}
        </p>
        <div v-if="session.state.error" class="entry-error" role="alert">
          <CircleAlert :size="19" aria-hidden="true" />
          <div>
            <p>{{ session.state.error.message }}</p>
            <p v-if="session.state.error.retryAfterSeconds !== null" class="muted">
              请至少等待 {{ session.state.error.retryAfterSeconds }} 秒后重试。
            </p>
            <small v-if="session.state.error.requestId"
              >请求编号：{{ session.state.error.requestId }}</small
            >
          </div>
        </div>
        <form v-if="canLogin" class="entry-form" @submit.prevent="submit">
          <label class="field" for="access-password"
            >访问密码<input
              id="access-password"
              v-model="password"
              type="password"
              name="password"
              autocomplete="current-password"
              :disabled="waiting"
              required
          /></label>
          <button class="button button-primary" type="submit" :disabled="waiting || !password">
            {{ waiting ? '正在验证…' : '登录工作区' }}
          </button>
        </form>
        <button
          v-else-if="session.state.error"
          class="button button-primary"
          type="button"
          :disabled="waiting"
          @click="reconnect"
        >
          <RefreshCw :size="17" aria-hidden="true" />重新连接
        </button>
        <p v-else class="connection-progress" role="status">
          <RefreshCw :size="17" aria-hidden="true" />正在连接，请稍候…
        </p>
        <p class="entry-footnote">
          已授权的设备共享病例。登录后默认只读，同一时间只能有一个页面编辑。
        </p>
      </section>
    </div>
    <p class="entry-safety">仅供辅助参考，不能替代专业牙科医生诊断。</p>
  </main>
</template>

<style scoped>
.session-entry {
  min-height: 100dvh;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: var(--space-6);
  padding: var(--space-8) var(--space-4);
}

.entry-layout {
  display: flex;
  align-items: center;
  justify-content: center;
  width: min(100%, 860px);
  gap: clamp(32px, 5vw, 72px);
}

.entry-plate {
  width: 42%;
  height: auto;
}

.entry-card {
  width: min(100%, 400px);
  min-width: 0;
  overflow-wrap: anywhere;
}

.entry-plate + .entry-card {
  border-left: 1px solid var(--border);
  padding-left: clamp(32px, 5vw, 72px);
}

.entry-card h1 {
  font-family: 'Songti SC', SimSun, serif;
  font-size: 32px;
  letter-spacing: 0.06em;
}

.entry-description {
  color: var(--text-secondary);
  margin-block: var(--space-3) var(--space-6);
  font-size: 16px;
}

.entry-form {
  display: grid;
  gap: var(--space-5);
}

.entry-error {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-4);
  background: var(--notice-bg);
  border: 1px solid var(--notice-border);
  border-radius: var(--radius-md);
  margin-bottom: var(--space-5);
}

.entry-error svg {
  flex: none;
  margin-top: var(--space-1);
}

.entry-error small {
  display: block;
  color: var(--text-secondary);
  margin-top: var(--space-2);
  font-size: 14px;
  overflow-wrap: anywhere;
}

.connection-progress {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--text-secondary);
}

.entry-footnote {
  margin-top: var(--space-6);
  padding-top: var(--space-5);
  border-top: 1px solid var(--border);
  color: var(--text-secondary);
  font-size: 14px;
}

.entry-safety {
  color: var(--text-muted);
  text-align: center;
  font-size: 14px;
}

@media (width <= 720px) {
  .entry-layout {
    flex-direction: column;
    gap: var(--space-4);
  }

  .entry-plate {
    width: clamp(124px, 38vw, 180px);
  }

  .entry-plate + .entry-card {
    border: 0;
    padding: 0;
  }

  .entry-card h1 {
    font-size: 26px;
  }
}

@media (height <= 580px) and (width <= 720px) {
  .entry-plate {
    display: none;
  }
}
</style>
