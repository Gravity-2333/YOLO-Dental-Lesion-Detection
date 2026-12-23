<script setup lang="ts">
defineProps<{empty:boolean}>();
defineEmits<{open:[destination:string]}>();
const records=[{id:'023',name:'全景影像复核',date:'今天 08:56',state:'已复核'},{id:'022',name:'单张影像检测',date:'昨天 16:20',state:'待复核'},{id:'021',name:'全景影像检测',date:'昨天 10:35',state:'已保存'}];
</script>
<template><section class="records"><div class="section-heading"><h2>最近记录 <span>RECENT</span></h2><button class="text-button" @click="$emit('open','病例档案')">全部 <span>↗</span></button></div><div v-if="empty" class="empty-records"><span>还没有记录</span><p>开始第一次检测后，记录会出现在这里。</p></div><button v-for="record in empty?[]:records" :key="record.id" class="record-row" @click="$emit('open',`现有病例 ${record.id}`)"><span class="record-id">{{record.id}}</span><span class="record-name">{{record.name}}<small>{{record.date}}</small></span><span class="record-state" :class="{pending:record.state==='待复核'}">{{record.state}}</span><span class="row-arrow">↗</span></button></section></template>
