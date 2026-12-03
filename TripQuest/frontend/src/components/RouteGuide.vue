<script setup lang="ts">
import {computed} from 'vue';
import type {Trip} from '../store';
const props=defineProps<{trip:Trip;stopId?:string;busy?:boolean}>();
const emit=defineEmits<{refresh:[];focus:[point:{lng:number;lat:number}]}>();
const stop=computed(()=>props.trip.stops.find(s=>s.id===props.stopId));
const leg=computed(()=>props.trip.route?.provider==='baidu'?props.trip.route.legs?.find(l=>l.stop_id===props.stopId):undefined);
const from=computed(()=>leg.value?.from_uid===props.trip.origin.place?.uid?props.trip.origin.place?.name:props.trip.stops.find(s=>s.place?.uid===leg.value?.from_uid)?.place?.name);
const mode=computed(()=>({walking:'步行',driving:'驾车',cycling:'骑行'}[leg.value?.transport||props.trip.route?.transport||'']||'道路路线'));
</script>
<template>
 <section class="route-guide" aria-label="当前路段指引" v-if="stop">
  <header><div><small>百度地图 · 当前路段</small><h3>{{from?from+' → ':''}}{{stop.place?.name||stop.name}}</h3></div><span v-if="leg">{{mode}} · {{(leg.distance_m/1000).toFixed(2)}} km · 约 {{Math.round(leg.duration_s/60)}} 分钟</span></header>
  <p v-if="stop.navigation_reason">{{stop.navigation_reason}}</p>
  <ol v-if="leg?.steps?.length"><li v-for="(step,i) in leg.steps" :key="i"><button v-if="step.position" @click="emit('focus',step.position)" :aria-label="'在地图查看第'+(i+1)+'步：'+step.description"><b>{{i+1}}</b><span>{{step.description}}<small>至下一步 {{Math.round(step.distance_m)}} 米</small></span></button><div v-else><b>{{i+1}}</b><span>{{step.description}}<small>至下一步 {{Math.round(step.distance_m)}} 米</small></span></div></li></ol>
  <p v-else-if="leg?.distance_m===0">起终点重合，无需移动。</p>
  <p v-else-if="leg&&mode==='驾车'">本段道路已在地图绘制。当前网页地图接口未提供逐路口驾车指引，尚不支持语音和实时偏航重算。</p>
  <div v-else-if="leg&&leg.steps===undefined" class="guide-empty"><p>这份已保存路线还没有分步说明，更新后会显示百度返回的指引。</p><button :disabled="busy" @click="emit('refresh')">{{busy?'正在更新…':'更新路线详情'}}</button></div>
  <p v-else-if="leg">百度本次未返回分步说明，地图保留已取得的道路路线。</p>
  <p v-else>这一站尚未算出道路路线；生成当天路线后，会在此显示可用的路段指引。</p>
 </section>
</template>
<style scoped>
.route-guide{padding:18px 20px;border-top:1px solid #dfdfca;background:#fffdf5;color:#655d45}.route-guide header{display:flex;align-items:center;justify-content:space-between;gap:14px}.route-guide header small{font-size:11px;color:#8b956d}.route-guide h3{font-size:14px;line-height:1.7;margin:5px 0}.route-guide header>span{font-size:11px;white-space:nowrap;color:#7c8b54}.route-guide p{font-size:12px;line-height:1.8;color:#9a8b6e;margin:8px 0 0}.route-guide ol{list-style:none;padding:0;margin:12px 0 0;max-height:230px;overflow:auto}.route-guide li button,.route-guide li>div{display:flex;align-items:flex-start;gap:12px;width:100%;text-align:left;padding:11px 4px;border-top:1px solid #ecebdc;color:inherit;font-size:13px;line-height:1.8}.route-guide li button:hover{background:#f2f5e7}.route-guide b{display:grid;place-items:center;background:#edf1dc;color:#71854c;border-radius:50%;width:24px;height:24px;flex-shrink:0;font-size:11px}.route-guide li small{display:block;color:#9c9175;font-size:11px}.guide-empty button{color:#6d8248;border:1px solid #d7ddc3;border-radius:18px;padding:7px 13px;margin-top:10px;font-size:12px}@media(max-width:640px){.route-guide{padding:14px 16px}.route-guide header{display:block}.route-guide ol{max-height:180px}}
</style>
