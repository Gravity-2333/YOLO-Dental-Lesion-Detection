<script setup lang="ts">
import { computed, ref } from "vue";
import RecordList from "./RecordList.vue";
import PrototypeDialog from "./PrototypeDialog.vue";
const scenario = ref("normal");
const modal = ref("");
const editable = computed(
  () => scenario.value !== "readonly" && scenario.value !== "offline",
);
const status = computed(() =>
  scenario.value === "offline"
    ? "连接已断开 · 暂停编辑"
    : scenario.value === "readonly"
      ? "已连接 · 当前只读"
      : "已连接 · 可以编辑",
);
const hasRecords = computed(() => scenario.value !== "empty");
function openRecord(name: string) {
  modal.value = name;
}
</script>

<template>
  <div class="prototype enamel">
    <div class="workspace">
      <header class="site-header">
        <a class="brand" href="#" @click.prevent="modal = ''"
          ><span
            >DENTAL<span class="brand-sub">影像辅助阅片工作区</span></span
          ></a
        >
        <nav aria-label="主导航">
          <button class="nav-active" @click="modal = ''">工作区</button
          ><button @click="modal = '病例档案'">病例档案</button
          ><button @click="modal = '使用说明'">使用说明</button>
        </nav>
        <div class="identity">
          <span class="status-dot" :class="{ muted: !editable }"></span
          ><span>个人工作区</span>
        </div>
      </header>

      <main class="enamel-main studio">
        <div class="workspace-heading"><div><h1>影像工作区</h1><p>10 月 28 日，星期三</p></div><button class="new-detection" :disabled="!editable" @click="modal = '开始检测'">＋ 新的检测</button></div>
        <section v-if="hasRecords" class="active-review">
          <div class="active-image"><img src="../assets/panorama.jpg" alt="牙科全景示例影像"></div>
          <div class="active-details"><div class="active-kicker"><span>继续上次工作</span><span>09:42 已保存</span></div><h2>病例 <span>024</span></h2><p class="active-patient">示例档案 A <span>·</span> 全景影像</p><div class="active-progress"><span>2 项待复核</span><span>已确认 4 / 6</span></div><div class="progress-track"><span></span></div><button class="continue-button" :disabled="!editable" @click="modal = '继续复核'">继续复核</button></div>
        </section>
        <section v-else class="first-detection"><h3>从第一张影像开始。</h3><p>完成检测后，你可以随时回到这里继续复核。</p><button class="text-button" :disabled="!editable" @click="modal = '开始检测'">开始第一次检测 →</button></section>
        <p v-if="!editable" class="access-notice">{{ status }}。可查看记录，暂不可编辑。</p>
        <RecordList :empty="!hasRecords" @open="openRecord" />
      </main>

      <footer class="site-footer">
        <span>DENTAL / 釉白工作区</span><span>原型预览 / 示例数据</span>
        <label>预览状态 <select v-model="scenario"><option value="normal">日常工作</option><option value="empty">首次使用</option><option value="readonly">只读模式</option><option value="offline">连接断开</option></select></label>
      </footer>
    </div>
    <PrototypeDialog
      v-if="modal"
      :title="modal"
      :editable="editable"
      :empty="!hasRecords"
      @close="modal = ''"
      @open="openRecord"
    />
  </div>
</template>
