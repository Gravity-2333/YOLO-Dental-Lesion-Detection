<script setup lang="ts">
defineProps<{empty:boolean}>();
defineEmits<{open:[destination:string]}>();
const records=[{id:'023',name:'全景影像复核',date:'今天 08:56',state:'已复核'},{id:'022',name:'单张影像检测',date:'昨天 16:20',state:'待复核'},{id:'021',name:'全景影像检测',date:'昨天 10:35',state:'已保存'}];
</script>
<template><section class="records"><div class="section-heading"><h2>最近记录</h2><button class="text-button" @click="$emit('open','病例档案')">查看全部</button></div><div v-if="empty" class="empty-records"><span>还没有记录</span><p>开始第一次检测后，记录会出现在这里。</p></div><button v-for="record in empty?[]:records" :key="record.id" class="record-row" @click="$emit('open',`现有病例 ${record.id}`)"><span class="record-name"><span class="record-id">#{{record.id}}</span>{{record.name}}</span><time class="record-time">{{record.date}}</time><span class="status-badge" :class="record.state==='待复核'?'status-pending':record.state==='已复核'?'status-reviewed':'status-saved'">{{record.state}}</span></button></section></template>
