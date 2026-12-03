<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch,nextTick,toRaw} from 'vue';
import {PhPlus,PhMinus,PhCrosshair} from '@phosphor-icons/vue';
import type {Trip} from '../store';
import {loadBaidu,mapSdkState} from '../services/baidu';
import {roadPaths,visibleRoadPaths,drawRoadRoutes,viewportBounds} from '../services/routeGeometry';
import {stopNearMapClick} from '../services/mapClicks';
const windowHost=location.host;
const props=defineProps<{trip:Trip;selected?:string;focusStop?:string;focusPoint?:{lng:number;lat:number}|null;compact?:boolean}>();
const emit=defineEmits<{select:[id:string];plan:[]}>();
const paths=computed(()=>roadPaths(toRaw(props.trip.route)));
const visiblePaths=computed(()=>visibleRoadPaths(toRaw(props.trip.route),props.trip.stops));
const hiddenCount=computed(()=>paths.value.length-visiblePaths.value.length);
const frame=ref<HTMLElement>();
let observer:ResizeObserver;
const mapElement=ref<HTMLElement>(),mapError=ref(''),mapLoaded=ref(false);
let sdk:any,map:any,disposed=false,tileTimer:number|undefined,lastView='',initializing=false,renderFrame:number|undefined,lastOverlayClick=0;
function selectOverlay(id:string){lastOverlayClick=Date.now();emit('select',id);}
function escapeLabel(text:string){return text.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]!));}
function showRealData(){
 if(!map||!sdk)return;map.clearOverlays();const viewport:any[]=drawRoadRoutes(sdk,map,toRaw(props.trip.route),props.selected,props.trip.stops);
 const located=props.trip.stops.filter(s=>s.place);
 const origin=props.trip.origin.place;if(origin){const point=new sdk.Point(origin.lng,origin.lat);if(!paths.value.length)viewport.push(point);const marker=new sdk.Marker(point);const label=new sdk.Label('起点 · '+escapeLabel(props.trip.origin.name),{offset:new sdk.Size(20,-12)});label.setStyle({color:'#a27b35',backgroundColor:'#fff9ed',border:'1px solid #ded0ae',padding:'5px 8px'});marker.setLabel(label);const sameStop=located.find(s=>s.place!.lng===origin.lng&&s.place!.lat===origin.lat);if(sameStop){const select=()=>selectOverlay(sameStop.id);marker.addEventListener('click',select);label.addEventListener('click',select);}map.addOverlay(marker);}
 for(const stop of located){const p=stop.place!,point=new sdk.Point(p.lng,p.lat);if(!paths.value.length)viewport.push(point);const marker=new sdk.Marker(point);const prefix=stop.status==='completed'?'✓ ':stop.status==='skipped'?'— ':'';const label=new sdk.Label(`${prefix}${props.trip.stops.indexOf(stop)+1}. ${escapeLabel(stop.name)}`,{offset:new sdk.Size(20,-12)});label.setStyle({color:stop.id===props.selected?'#b57f35':'#576d34',backgroundColor:'#fffaf0',border:'1px solid #d4dcb5',padding:'5px 9px',borderRadius:'8px',fontSize:props.compact?'11px':'13px'});marker.setLabel(label);const select=()=>selectOverlay(stop.id);marker.addEventListener('click',select);label.addEventListener('click',select);map.addOverlay(marker);}

 const corners=viewportBounds(viewport),view=corners.map(p=>new sdk.Point(p.lng,p.lat));
 const key=JSON.stringify([props.trip.id,props.trip.city,corners]);
 if(key!==lastView){lastView=key;if(view.length>1)map.setViewport(view,{margins:[75,70,120,70],enableAnimation:false});else if(view.length===1)map.centerAndZoom(view[0],15);else map.centerAndZoom(props.trip.city==='待填写'?'北京市':props.trip.city,12);}
}
async function initializeMap(){
 if(initializing)return;initializing=true;
 mapError.value='';mapLoaded.value=false;await nextTick();
 try{sdk=await loadBaidu();if(disposed||!mapElement.value)return;map?.destroy?.();map=new sdk.Map(mapElement.value);map.enableScrollWheelZoom(true);map.enableAutoResize();map.addEventListener('click',(event:any)=>{if(Date.now()-lastOverlayClick<250)return;const id=stopNearMapClick(map,sdk,props.trip.stops,event.pixel);if(id)emit('select',id);});map.addEventListener('tilesloaded',()=>{mapLoaded.value=true;clearTimeout(tileTimer);mapError.value='';});showRealData();focusLeg(props.focusStop);tileTimer=window.setTimeout(()=>{if(!mapLoaded.value)mapError.value='地图底图尚未加载，请检查网络、JavaScript API 权限，以及本地域名的 Referer 白名单。';},25000);}
 catch(error){mapError.value=(error as Error).message;}finally{initializing=false;}
}
watch(()=>mapSdkState.value,state=>{if(state==='ready'&&!map&&!initializing&&!disposed&&mapElement.value)initializeMap();});
function resize(){map?.checkResize?.();}
function scheduleRender(){if(renderFrame!==undefined)cancelAnimationFrame(renderFrame);renderFrame=requestAnimationFrame(()=>{renderFrame=undefined;if(disposed)return;try{showRealData();focusLeg(props.focusStop);}catch{mapError.value='地图绘制暂未完成，可重新加载；地点与行程已保留。';}});}
function focusLeg(id?:string){const leg=visiblePaths.value.find(l=>l.stop_id===id);if(map&&sdk&&leg&&leg.polyline.length>1)map.setViewport(viewportBounds(toRaw(leg.polyline)).map(p=>new sdk.Point(p.lng,p.lat)),{margins:[65,60,100,60],enableAnimation:false});}

function resetView(){lastView='';showRealData();}
function zoomMap(direction:number){if(direction>0)map?.zoomIn();else map?.zoomOut();}
watch(()=>props.focusPoint,point=>{if(map&&sdk&&point){map.centerAndZoom(new sdk.Point(point.lng,point.lat),17);}});
onMounted(()=>{observer=new ResizeObserver(resize);if(frame.value)observer.observe(frame.value);initializeMap();});
onBeforeUnmount(()=>{disposed=true;clearTimeout(tileTimer);if(renderFrame!==undefined)cancelAnimationFrame(renderFrame);observer?.disconnect();map?.destroy?.();});
// Watch only the visible day's map inputs, not the whole multi-day document/route tree.
watch([()=>props.trip.id,()=>props.trip.city,()=>props.trip.origin.place,()=>props.trip.route,
 ()=>props.trip.stops.map(s=>[s.id,s.name,s.place,s.status]),()=>props.selected,()=>props.focusStop],scheduleRender,{flush:'post'});

</script>
<template>
 <div ref="frame" class="map-view" :class="{compact,live:true}">
  <div ref="mapElement" class="baidu-map-stage" aria-label="百度真实地图"></div>
  <div v-if="!mapLoaded&&!mapError" class="map-loading" role="status">正在加载百度地图…</div>
  <div v-if="mapError" class="map-error-panel" :class="{withRoads:!!map&&paths.length>0}" role="alert"><strong>百度地图暂未加载</strong><p>{{mapError}}</p><small>当前访问域名：{{windowHost}}</small><button @click="initializeMap">重新加载</button></div>
  <span class="map-mode">{{'百度地图 · '+(trip.route?.provider==='baidu'?(trip.route.complete===false?'部分道路路线':'真实交通路线'):`${trip.stops.filter(s=>!!s.place).length}/${trip.stops.length} 地点已定位`)}}</span>
  <div v-if="!mapError&&(trip.route?.provider!=='baidu'||(!paths.length&&trip.route.distance_m>0))" class="route-empty"><strong>尚未生成可显示的道路路线</strong><span>当前仅有点位或旧路线数据，点击生成后展示实际道路折线。</span><button v-if="!compact" @click="emit('plan')">生成当天路线</button></div>
  <div v-else-if="!mapError&&trip.route?.provider==='baidu'" class="route-legend"><span class="line-sample"></span>{{paths.length?`${visiblePaths.length} 段道路显示中${hiddenCount?` · ${hiddenCount} 段已打卡隐藏`:''}${trip.route.complete===false?' · 尚有缺失路段':''}${visiblePaths.some(leg=>leg.stop_id===selected)?' · 蓝色为当前路段':''}`:'起终点重合，无需移动'}}<button @click="resetView">查看全程</button></div>
  <div v-if="!compact" class="map-controls"><button aria-label="放大地图" @click="zoomMap(1)"><PhPlus/></button><button aria-label="缩小地图" @click="zoomMap(-1)"><PhMinus/></button><button aria-label="重置视图" @click="resetView"><PhCrosshair/></button></div>
 </div>
</template>

<style scoped>
.baidu-map-stage{position:absolute;inset:0;width:100%;height:100%;background:#e9ede0}.live .map-mode{top:12px;bottom:auto;left:12px;z-index:5;background:#fffaf0ee;box-shadow:0 2px 7px #463b2520}.live .map-controls{z-index:5;bottom:70px}.map-loading{position:absolute;inset:0;z-index:4;display:flex;align-items:center;justify-content:center;background:#f8f6e8e8;color:#839450;font-size:14px}.map-error-panel{position:absolute;inset:0;z-index:6;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:24px;text-align:center;background:#faf6e9}.map-error-panel strong{font-size:18px}.map-error-panel p{font-size:13px;color:#9c8b6c;line-height:1.9;max-width:350px;margin-top:13px}.map-error-panel small{font-size:11px;color:#b4a281;margin:12px 0}.map-error-panel button{padding:9px 19px;border-radius:22px;background:#7b8e4b;color:#fff9eb;margin-top:10px;font-size:13px}.compact .map-error-panel{padding:16px}.compact .map-error-panel strong{font-size:15px}.compact .map-error-panel p{font-size:11px;margin-top:7px}
</style>

<style scoped>.route-empty,.route-legend{position:absolute;bottom:18px;left:16px;right:66px;z-index:5;background:#fffdf1f5;border:1px solid #d9dfbd;border-radius:12px;padding:12px 14px;box-shadow:0 3px 12px #48582d20}.route-empty{display:grid;gap:7px}.route-empty strong{font-size:14px;color:#677e39}.route-empty span{font-size:11px;line-height:1.7;color:#968765}.route-empty button,.route-legend button{color:#fff;background:#708c43;padding:7px 12px;border-radius:16px;font-size:12px;justify-self:start}.route-legend{display:flex;flex-wrap:wrap;align-items:center;gap:9px;font-size:11px;color:#637c3a}.route-legend button{margin-left:auto;font-size:11px}.line-sample{width:25px;height:5px;background:#3f8739;border-radius:4px}.compact .route-empty{right:16px;bottom:12px;padding:10px}.compact .route-empty span{font-size:10px}</style>

<style scoped>.map-error-panel.withRoads{inset:12px 12px auto;padding:10px 14px;display:block;text-align:left;border:1px solid #ead9b3;border-radius:12px;background:#fff7e6ed}.map-error-panel.withRoads strong{font-size:13px}.map-error-panel.withRoads p{font-size:11px;max-width:none;line-height:1.5;margin:5px 0}.map-error-panel.withRoads small{display:none}.map-error-panel.withRoads button{font-size:10px;padding:5px 9px;margin:4px 8px 0 0}</style>
