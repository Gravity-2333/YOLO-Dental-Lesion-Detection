<script setup lang="ts">
import { defineAsyncComponent, ref } from 'vue'
import { HardDrive, Info, SlidersHorizontal } from '@lucide/vue'
import { SwitchRoot, SwitchThumb } from 'reka-ui'
import PreviewAction from '@/shared/ui/PreviewAction.vue'

const autoSave = ref(false)
const enhanceContrast = ref(false)
const buildId = __BUILD_ID__
const preview = __APP_MODE__ === 'layout-preview'
const SettingsMaintenance = defineAsyncComponent(() => import('./SettingsMaintenance.vue'))
const SettingsDetection = defineAsyncComponent(() => import('./SettingsDetection.vue'))
</script>

<template>
  <div class="page-heading">
    <h1>偏好设置</h1>
    <PreviewAction v-if="preview" text="保存偏好" primary />
  </div>
  <div class="settings-grid">
    <SettingsDetection v-if="!preview" />
    <section v-else class="panel" aria-labelledby="detection-settings">
      <div class="panel-heading">
        <h2 id="detection-settings">
          <SlidersHorizontal :size="18" aria-hidden="true" /> 检测偏好
        </h2>
        <span class="status-badge">仅预览</span>
      </div>
      <div class="panel-body">
        <div class="form-grid">
          <label class="field"
            >默认模型<select disabled>
              <option>预览未加载模型</option>
            </select></label
          ><label class="field"
            >运行设备<select disabled>
              <option>自动选择</option>
            </select></label
          >
        </div>
        <div class="setting-row">
          <div>
            <label for="autosave">自动保存完整病例</label>
            <p>开启后，每张检测成功的影像单独保存。</p>
          </div>
          <SwitchRoot id="autosave" v-model="autoSave" class="switch">
            <SwitchThumb class="switch-thumb" />
          </SwitchRoot>
        </div>
        <div class="setting-row">
          <div>
            <label for="clahe">低对比度增强（CLAHE）</label>
            <p>用于低对比度影像，检测时记录实际入模图。</p>
          </div>
          <SwitchRoot id="clahe" v-model="enhanceContrast" class="switch">
            <SwitchThumb class="switch-thumb" />
          </SwitchRoot>
        </div>
        <p class="settings-preview">
          <Info :size="16" aria-hidden="true" />预览时修改的开关不会保存。
        </p>
      </div>
    </section>
    <section class="panel" aria-labelledby="workspace-settings">
      <div class="panel-heading">
        <h2 id="workspace-settings"><HardDrive :size="18" aria-hidden="true" /> 主机维护</h2>
      </div>
      <div class="panel-body">
        <SettingsMaintenance v-if="!preview" />
        <div class="maintenance-item">
          <h3>在主机维护工具中操作</h3>
          <dl>
            <dt>数据管理</dt>
            <dd>设置数据目录、备份、校验、恢复和永久清理。</dd>
            <dt>访问设置</dt>
            <dd>修改访问密码、允许访问的地址和 HTTPS 证书。</dd>
          </dl>
        </div>
      </div>
    </section>
  </div>
  <p class="build-info">{{ preview ? '预览版本' : '应用版本' }} {{ buildId }}</p>
</template>

<style scoped>
.settings-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-5);
}

.panel-heading h2 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.setting-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-5);
  padding-block: var(--space-6);
  border-bottom: 1px solid var(--border);
}

.setting-row label {
  font-weight: 550;
}

.setting-row p {
  color: var(--text-secondary);
  font-size: 14px;
  margin-top: var(--space-1);
}

.switch {
  position: relative;
  flex: none;
  padding: 3px;
  border: 0;
  width: 52px;
  height: 44px;
  background: transparent;
}

.switch::before {
  content: '';
  position: absolute;
  left: 4px;
  top: 9px;
  width: 44px;
  height: 26px;
  border-radius: 20px;
  background: var(--text-muted);
}

.switch[data-state='checked']::before {
  background: var(--accent);
}

.switch-thumb {
  position: relative;
  margin-left: 4px;
  display: block;
  width: 20px;
  height: 20px;
  background: var(--surface);
  border-radius: 50%;
  transform: translateX(0);
  transition: transform var(--motion-fast);
}

.switch-thumb[data-state='checked'] {
  transform: translateX(18px);
}

.settings-preview {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  color: var(--text-secondary);
  font-size: 14px;
  padding-top: var(--space-5);
}

.settings-preview svg {
  flex: none;
  margin-top: var(--space-1);
}

.maintenance-item:not(:first-child) {
  border-top: 1px solid var(--border);
  margin-top: var(--space-5);
  padding-top: var(--space-5);
}

.maintenance-item h3 {
  font-size: 16px;
  font-weight: 550;
}

.maintenance-item dl {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-3);
  margin: var(--space-3) 0 0;
  font-size: 14px;
}

.maintenance-item dd {
  margin: 0;
  color: var(--text-secondary);
}

.build-info {
  color: var(--text-muted);
  font-size: 14px;
  overflow-wrap: anywhere;
  margin-top: var(--space-6);
}

@media (width <= 1100px) {
  .settings-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
