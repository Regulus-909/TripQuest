<script setup lang="ts">
import {onBeforeUnmount,ref,watch} from 'vue';
import {api,type Place} from '../store';
import {searchPlaces} from '../services/baidu';
import PlaceSearch from './PlaceSearch.vue';
const props=defineProps<{tripId:string;day:number;stopId?:string;name:string;city:string;selected:Place|null;origin?:boolean}>();
const emit=defineEmits<{select:[place:Place];busy:[busy:boolean];reason:[reason:string];manual:[manual:boolean]}>();
const busy=ref(false),error=ref(''),reason=ref(''),manual=ref(false),stage=ref('');
let generation=0,timer:ReturnType<typeof setTimeout>|undefined;
async function recommend(){
 const id=++generation;error.value='';reason.value='';
 if(!props.name.trim()||props.name==='待设置起点'){emit('busy',false);return;}
 busy.value=true;emit('busy',true);
 const body={day_number:props.day,stop_id:props.stopId,...(props.origin?{origin_name:props.name}:{destination_name:props.name})};
 try{
  stage.value='正在根据出行方式检索入口或停车场…';
  const query=await api<{queries:string[];city:string}>(`/trips/${props.tripId}/navigation/queries`,'POST',body);
  const candidates:Place[]=[];
  for(const keyword of query.queries){
   const results=await searchPlaces(keyword,query.city);
   if(id!==generation)return;
   for(const place of results)if(!candidates.some(p=>p.uid===place.uid&&p.lng===place.lng&&p.lat===place.lat))candidates.push(place);
  }
  stage.value='AI 正在比较地图候选与当天安排…';
  const result=await api<{place:Place|null;reason:string}>(`/trips/${props.tripId}/navigation/recommend`,'POST',{...body,candidates:candidates.slice(0,24)});
  if(id!==generation)return;
  reason.value=result.reason;emit('reason',result.reason);
  if(result.place){emit('select',result.place);emit('manual',false);}else error.value='暂时不能可靠推荐导航点，未自动采用任意候选。可以补充信息后重试，或自行修改。';
 }catch(e){if(id===generation)error.value=(e as Error).message;}
 finally{if(id===generation){busy.value=false;emit('busy',false);}}
}
watch(()=>[props.name,props.stopId,props.day],()=>{
 clearTimeout(timer);++generation;busy.value=false;emit('busy',false);error.value='';reason.value='';
 if(!props.selected)timer=setTimeout(recommend,600);
},{immediate:true});
function override(place:Place){++generation;busy.value=false;emit('busy',false);emit('select',place);emit('manual',true);reason.value='你已自行修改导航点，可随时重新让 AI 推荐。';emit('reason',reason.value);}
onBeforeUnmount(()=>{clearTimeout(timer);++generation;emit('busy',false);});
</script>
<template>
 <section class="navigation-choice" aria-label="AI 导航点推荐">
  <strong>{{origin?'自动定位出发地点':'AI 推荐导航终点'}}</strong>
  <p v-if="busy" role="status">{{stage}}</p>
  <p v-if="error" role="alert" class="choice-error">{{error}}</p>
  <div v-if="selected" class="choice-selected"><b>{{selected.name}}</b><small>{{selected.address}}</small></div>
  <p v-if="reason">{{reason}}</p>
  <p class="choice-note">推荐以地图候选为依据；入口开放、停车余位和推车通行仍需现场核实。</p>
  <div class="choice-actions"><button type="button" :disabled="busy" @click="recommend">{{selected?'重新推荐':'重试自动推荐'}}</button><button type="button" :disabled="busy" @click="manual=!manual">{{manual?'收起修改':'我想修改导航点'}}</button></div>
  <PlaceSearch v-if="manual" :keyword="name" :city="city" :selected="selected" @select="override"/>
 </section>
</template>
<style scoped>
.navigation-choice{padding:16px;background:#f0f2df;border:1px solid #dce1bf;border-radius:13px;margin:16px 0}.navigation-choice>strong{font-size:14px;color:#708340}.navigation-choice p{font-size:12px!important;line-height:1.8!important;margin:10px 0!important;color:#8c8265}.choice-selected{display:grid;gap:6px;margin-top:12px;color:#687d3c}.choice-selected b{font-size:14px}.choice-selected small{font-size:11px;line-height:1.8}.navigation-choice .choice-error{color:#a3603d}.navigation-choice .choice-note{font-size:10px!important;color:#a19577}.choice-actions{display:flex;flex-wrap:wrap;gap:14px}.choice-actions button{font-size:12px;color:#768848;text-decoration:underline;text-underline-offset:4px;padding:3px 0}
</style>
