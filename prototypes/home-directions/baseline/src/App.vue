<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue';
import RecordList from './RecordList.vue';
const scenario=ref('normal');
const editable=computed(()=>!['readonly','offline'].includes(scenario.value));
const hasRecords=computed(()=>scenario.value!=='empty');
const status=computed(()=>scenario.value==='offline'?'连接已断开 · 暂停编辑':scenario.value==='readonly'?'已连接 · 当前只读':'已连接 · 可以编辑');
const notice=ref('');
let timer:ReturnType<typeof setTimeout>|undefined;
function navigate(destination:string){ notice.value=`首页入口：${destination}。正式接入后将打开项目现有页面。`; clearTimeout(timer); timer=setTimeout(()=>notice.value='',5000); }
onUnmounted(()=>clearTimeout(timer));
</script>
<template>
<div class="prototype enamel"><div class="workspace">
<header class="site-header"><a class="brand" href="#" aria-label="返回首页" @click.prevent="notice='' "><span class="brand-symbol">d<span>↗</span></span><span>DENTAL<span class="brand-sub">牙齿病变辅助检测</span></span></a><nav aria-label="主导航"><button class="nav-active" aria-current="page">首页</button><button @click="navigate('检测工作台')">检测工作台</button><button @click="navigate('病例档案')">病例档案</button></nav><div class="identity"><span class="status-dot" :class="{muted:!editable}"></span><span>个人工作区</span><b>本</b></div></header>
<main class="enamel-main">
<section class="enamel-hero"><div class="hero-copy"><p class="eyebrow">A LITTLE CLARITY. A BETTER START.</p><h1>每一次看见，<br>都更清晰<span class="accent">。</span></h1><p class="intro">从一张影像开始。<br>让观察有据，让每一步工作有迹可循。</p><div class="actions"><button class="primary" :disabled="!editable" @click="navigate('检测工作台')">开始新的检测 <span>↗</span></button><button class="text-button" @click="navigate('病例档案')">查看病例 <span>→</span></button></div><p class="connection"><span class="status-dot" :class="{muted:!editable}"></span>{{ status }}</p></div><div class="enamel-art"><span class="orbit orbit-one"></span><span class="orbit orbit-two"></span><div class="scan-frame"><div class="scan-top"><span>一张影像，无限细节</span><span>VIEW / 001</span></div><img src="../assets/panorama.jpg" alt="牙科全景示例影像"><div class="scan-bottom"><span>PANORAMIC VIEW</span><span>探索，从这里开始 ↗</span></div><i class="corner tl"></i><i class="corner tr"></i><i class="corner bl"></i><i class="corner br"></i></div><span class="art-caption">PRECISION, WITH A HUMAN TOUCH.</span></div></section>
<div class="enamel-bottom"><section class="resume-card"><p class="eyebrow">PICK UP WHERE YOU LEFT OFF</p><div class="resume-title"><h2>{{hasRecords?'思路，接着往下。':'你的第一份观察，从这里开始。'}}</h2><span class="bookmark">{{hasRecords?'草稿':'你好'}}</span></div><p>{{hasRecords?'示例病例 024 · 全景影像复核':'完成检测后，可以在这里继续复核。'}}</p><button class="text-button" :disabled="!hasRecords || !editable" @click="navigate('已有草稿复核页')">继续上次工作 <span>↗</span></button></section><RecordList :empty="!hasRecords" @open="navigate" /></div>
</main>
<footer class="site-footer"><span>DENTAL / 釉白首页</span><span>首页原型 · 示例记录 · 辅助阅片</span><label>预览状态 <select v-model="scenario"><option value="normal">日常工作</option><option value="empty">首次使用</option><option value="readonly">只读模式</option><option value="offline">连接断开</option></select></label></footer>
<div v-if="notice" class="home-notice" role="status">{{notice}}<button @click="notice=''" aria-label="关闭提示">×</button></div>
</div></div>
</template>
