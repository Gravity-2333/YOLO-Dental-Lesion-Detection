<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
defineProps<{ title: string; editable: boolean; empty: boolean }>();
const emit = defineEmits<{ close: []; open: [name: string] }>();
const dialog = ref<HTMLDialogElement>();
const filename = ref("");
const error = ref("");
const done = ref(false);
const oldFocus = document.activeElement;
function closeBackdrop(event: MouseEvent) { if (event.target === dialog.value) emit('close'); }
function selectFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0];
  done.value = false;
  error.value = "";
  filename.value = "";
  if (!file) return;
  if (!["image/png", "image/jpeg"].includes(file.type)) {
    error.value = "请选择 PNG 或 JPEG 图片。";
    return;
  }
  filename.value = file.name;
}
onMounted(() => dialog.value?.showModal());
onUnmounted(() => {
  if (oldFocus instanceof HTMLElement) oldFocus.focus();
});
</script>
<template>
  <dialog
    ref="dialog"
    class="prototype-dialog"
    @cancel.prevent="emit('close')"
    @click="closeBackdrop"
  >
    <header>
      <div>
        <p class="eyebrow">INTERACTIVE PREVIEW / 模拟体验</p>
        <h2>{{ title }}</h2>
      </div>
      <button class="close" aria-label="关闭弹窗" @click="emit('close')">
        ×
      </button>
    </header>
    <div v-if="title === '开始检测'" class="dialog-content">
      <p>体验新检测入口。文件仅用于显示名称，不上传、不运行模型。</p>
      <label class="upload-area"
        ><span>＋</span><strong>{{ filename || "选择一张牙科影像" }}</strong
        ><small>PNG / JPEG · 仅本地交互演示</small
        ><input
          type="file"
          accept="image/png,image/jpeg"
          :disabled="!editable"
          @change="selectFile"
      /></label>
      <p v-if="error" role="alert">{{ error }}</p>
      <button
        class="primary"
        :disabled="!filename || !editable || done"
        @click="done = true"
      >
        {{ done ? "演示流程已完成" : "模拟开始检测 →" }}
      </button>
      <p v-if="done" role="status">
        已完成模拟。正式接入后，这里会进入检测工作台。
      </p>
    </div>
    <div v-else-if="title === '病例档案'" class="dialog-content">
      <p>这里展示首页记录入口的交互，尚未连接真实病例。</p>
      <p v-if="empty">当前预览状态下没有病例记录。</p>
      <button
        v-for="id in empty ? [] : ['024', '023', '022', '021']"
        :key="id"
        class="dialog-record"
        @click="emit('open', `示例病例 ${id}`)"
      >
        示例病例 {{ id }} <span>查看 →</span>
      </button>
    </div>
    <div v-else-if="title === '使用说明'" class="dialog-content">
      <p>
        通过页脚状态选择器查看首次使用、只读和断线情形。
      </p>
      <p>
        “开始检测”可体验模拟文件选择；病例和草稿入口可打开详情。所有记录为模拟数据，示例影像沿用项目已有素材。
      </p>
    </div>
    <div v-else class="dialog-content">
      <div class="detail-image">
        <img src="../assets/panorama.jpg" alt="模拟记录的全景示例影像" />
      </div>
      <div class="detail-meta">
        <span>{{ title === '继续复核' ? '示例病例 024' : title }}</span
        ><span>{{ title === "继续复核" ? "复核草稿" : "只读详情预览" }}</span>
      </div>
      <p>这是首页原型中的示例内容。影像未运行检测，不展示模拟病灶或置信度。</p>
      <p v-if="!editable">当前为只读或断线状态，编辑操作不可用。</p>
      <button class="primary" @click="emit('close')">返回工作区</button>
    </div>
  </dialog>
</template>
