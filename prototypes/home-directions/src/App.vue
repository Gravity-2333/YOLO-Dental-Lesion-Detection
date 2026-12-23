<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue';
import RecordList from './RecordList.vue';
const scenario=ref('normal');
const debugPreview=new URLSearchParams(window.location.search).has('preview');
const menuOpen=ref(false);
const editable=computed(()=>!['readonly','offline'].includes(scenario.value));
const hasRecords=computed(()=>scenario.value!=='empty');
const status=computed(()=>scenario.value==='offline'?'检测服务离线 · 暂停编辑':scenario.value==='readonly'?'检测服务已连接 · 只读访问':'检测服务已连接 · 允许修改病例');
const notice=ref('');
let timer:ReturnType<typeof setTimeout>|undefined;
function navigate(destination:string){ notice.value=`首页入口：${destination}。正式接入后将打开项目现有页面。`; clearTimeout(timer); timer=setTimeout(()=>notice.value='',5000); }
onUnmounted(()=>clearTimeout(timer));
</script>
<template>
<div class="home"><div class="shell">
<header class="header"><a href="#" class="brand" aria-label="返回首页" @click.prevent="notice=''">DENTAL<span>牙齿病变辅助检测</span></a><button class="menu-toggle" :aria-expanded="menuOpen" aria-controls="home-nav" @click="menuOpen=!menuOpen">{{menuOpen?'收起菜单':'菜单'}}</button><nav id="home-nav" aria-label="主导航" :class="{open:menuOpen}"><button aria-current="page">首页</button><button @click="navigate('检测工作台')">检测工作台</button><button @click="navigate('病例档案')">病例档案</button></nav><span class="account">个人工作区</span></header>
<main>
<section class="welcome"><div><h1>{{hasRecords?'欢迎回来':'欢迎使用 DENTAL'}}</h1><p class="service"><span :class="{ unavailable: !editable }"></span>{{ status }}</p></div><div class="welcome-actions"><button class="primary" :disabled="!editable" @click="navigate('检测工作台')"><span aria-hidden="true">＋</span>开始检测</button></div></section>
<section class="continue-section" aria-labelledby="continue-heading"><div class="section-heading"><h2 id="continue-heading">继续工作</h2></div>
<div v-if="hasRecords" class="task-grid"><button class="task-card draft" :disabled="!editable" @click="navigate('已有草稿复核页')"><span class="task-copy"><span class="task-type">示例病例 024</span><strong>全景影像复核</strong></span><span class="status-badge status-draft">未完成</span><span class="task-action">继续复核 <span aria-hidden="true">›</span></span></button><button class="task-card pending" :disabled="!editable" @click="navigate('现有病例 022 复核页')"><span class="task-copy"><span class="task-type">示例病例 022 · 昨天 16:20</span><strong>单张影像检测</strong></span><span class="status-badge status-pending">待复核</span><span class="task-action">打开记录 <span aria-hidden="true">›</span></span></button></div>
<div v-else class="empty-task"><h3>还没有未完成的工作</h3><p>开始检测后，可在这里继续复核。</p><button class="secondary" :disabled="!editable" @click="navigate('检测工作台')">开始第一次检测</button></div>
</section>
<RecordList :empty="!hasRecords" @open="navigate" />
</main>
<footer><span>辅助检测结果需经人工复核</span><span>原型演示 · 示例记录</span></footer>
<div v-if="debugPreview" class="preview-tools"><label>预览状态 <select v-model="scenario"><option value="normal">日常工作</option><option value="empty">首次使用</option><option value="readonly">只读模式</option><option value="offline">连接断开</option></select></label></div>

<div v-if="notice" class="notice" role="status">{{notice}}<button @click="notice=''" aria-label="关闭提示">×</button></div>
</div></div>
</template>
