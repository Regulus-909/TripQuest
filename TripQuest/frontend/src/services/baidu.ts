import {ref} from 'vue';
import {abortable,checkTask,isCancelled} from './routeTask';
import type {Place,Trip,RouteInfo,RouteStep} from '../store';

const browserAk=(import.meta.env.VITE_BAIDU_BROWSER_AK||'').trim();
export const browserMapEnabled=Boolean(browserAk);
export const mapSdkState=ref<'unconfigured'|'loading'|'ready'|'error'>(browserMapEnabled?'loading':'unconfigured');
let sdkPromise:Promise<any>|null=null;
declare global {interface Window {BMapGL?:any;__tripQuestBaiduReady?:()=>void}}

export function loadBaidu():Promise<any>{
 if(!browserMapEnabled)return Promise.reject(new Error('尚未配置浏览器端地图 AK。'));
 if(window.BMapGL?.Map){mapSdkState.value='ready';return Promise.resolve(window.BMapGL);}
 if(sdkPromise)return sdkPromise;
 mapSdkState.value='loading';
 sdkPromise=new Promise((resolve,reject)=>{
  document.getElementById('tripquest-baidu-sdk')?.remove();
  const script=document.createElement('script');script.id='tripquest-baidu-sdk';script.async=true;
  let settled=false;
  const fail=(message='百度地图 SDK 未能加载，当前无法取得道路折线；原有地点已保留。')=>{if(settled)return;settled=true;clearTimeout(timer);mapSdkState.value='error';sdkPromise=null;script.remove();reject(new Error(message));};
  const timer=window.setTimeout(()=>fail('百度地图 SDK 连接超时，尚未进入道路算路。请在可访问百度地图的网络下重试。'),25000);
  window.__tripQuestBaiduReady=()=>{if(settled)return;if(!window.BMapGL?.Map){fail();return;}settled=true;clearTimeout(timer);mapSdkState.value='ready';resolve(window.BMapGL);};
  script.onerror=()=>fail();
  script.src='https://api.map.baidu.com/api?v=1.0&type=webgl&ak='+encodeURIComponent(browserAk)+'&callback=__tripQuestBaiduReady';
  document.head.appendChild(script);
 });
 return sdkPromise;
}

const searchCache=new Map<string,Place[]>();
export async function searchPlaces(keyword:string,city:string,options:{near?:{center:Place;radius_m:number};fresh?:boolean;signal?:AbortSignal}={}):Promise<Place[]>{
 if(!keyword.trim()||!city.trim()||city==='待填写')throw new Error('请先确定当天城市和要搜索的地点。');
 checkTask(options.signal);
 const cacheKey=city+'\n'+keyword.trim();if(!options.fresh&&!options.near&&searchCache.has(cacheKey))return searchCache.get(cacheKey)!;
 const sdk=await abortable(loadBaidu(),options.signal);
 return new Promise((resolve,reject)=>{
  let completed=false,search:any;
  const abort=()=>finish(new DOMException('任务已取消','AbortError'));
  const timer=window.setTimeout(()=>finish(new Error('百度地点搜索超时，请重试。')),25000);
  function finish(error?:Error,places:Place[]=[]){if(completed)return;completed=true;clearTimeout(timer);options.signal?.removeEventListener('abort',abort);if(error){search?.clearResults?.();reject(error);}else{if(!options.near&&places.length)searchCache.set(cacheKey,places);resolve(places);}}
  options.signal?.addEventListener('abort',abort,{once:true});
  try{search=new sdk.LocalSearch(city,{pageCapacity:8,onSearchComplete:(result:any)=>{
   try{
    if(search.getStatus()!==0){finish(new Error('百度地点检索失败，暂时不能核查真实位置，请检查网络与地图检索权限。'));return;}
    const places:Place[]=[];
    for(let i=0;i<Math.min(result?.getCurrentNumPois?.()||0,8);i++){
     const poi=result.getPoi(i);if(!poi?.point||!Number.isFinite(poi.point.lng)||!Number.isFinite(poi.point.lat))continue;
     places.push({provider:'baidu',uid:String(poi.uid||''),name:String(poi.title||keyword),address:String(poi.address||''),city:String(poi.city||city),lng:poi.point.lng,lat:poi.point.lat,coord_type:'BD09LL'});
    }
    finish(undefined,places);
   }catch{finish(new Error('百度地点数据读取失败，未采用不完整位置。'));}
  }});
  if(options.signal?.aborted){abort();return;}
  if(options.near){const {center,radius_m}=options.near;search.searchNearby(keyword.trim(),new sdk.Point(center.lng,center.lat),radius_m);}
  else search.search(keyword.trim(),{forceLocal:true});
  }catch{finish(new Error('百度地点工具无法执行，当前未采用候选位置。'));}
 });
}

export interface MapToolCall {id:string;name:'search_map_places'|'search_nearby_places'|'verify_map_candidate';keyword:string;city:string;center?:Place;radius_m?:number}
export async function executeMapTool(call:MapToolCall,signal?:AbortSignal):Promise<{places:Place[]}>{
 if(!['search_map_places','search_nearby_places','verify_map_candidate'].includes(call.name))throw new Error('不支持的地图工具');
 const nearby=call.name!=='search_map_places';
 if(nearby&&(!call.center||!Number.isFinite(call.center.lat)||!Number.isFinite(call.center.lng)||!Number.isFinite(call.radius_m)||call.radius_m!<100||call.radius_m!>5000))throw new Error('地图工具缺少有效的已知中心点或检索范围');
 const places=await searchPlaces(call.keyword,call.city,{fresh:true,signal,near:nearby?{center:call.center!,radius_m:call.radius_m!}:undefined});
 return {places};
}

// GL provides walking/riding step descriptions; its driving API does not.
export function readRouteSteps(plan:any,mode:string):RouteStep[]{
 if(mode==='driving')return [];
 const steps:RouteStep[]=[];
 for(let i=0;i<plan.getNumRoutes();i++){
  const route=plan.getRoute(i);
  for(let j=0;j<(route.getNumSteps?.()||0);j++){
   try{
    const step=route.getStep(j),raw=step.getDescription(false);
    if(typeof raw!=='string')continue;
    const description=raw.replace(/<[^>]*>/g,'').trim();
    const distance_m=Number(step.getDistance(false)),point=step.getPosition?.();
    if(!description||!Number.isFinite(distance_m)||distance_m<0)continue;
    const position=point&&Number.isFinite(point.lng)&&Number.isFinite(point.lat)&&Math.abs(point.lng)<=180&&Math.abs(point.lat)<=90?{lng:point.lng,lat:point.lat}:null;
    steps.push({description,distance_m,position});
   }catch{/* Missing step text must not discard a valid road route. */}
  }
 }
 return steps;
}

async function travelLeg(from:Place,to:Place,city:string,mode:'walking'|'driving'|'cycling'):Promise<{distance_m:number;duration_s:number;polyline:{lng:number;lat:number}[];steps:RouteStep[]}>{
 if(from.lng===to.lng&&from.lat===to.lat)return {distance_m:0,duration_s:0,polyline:[{lng:from.lng,lat:from.lat}],steps:[]};
 const sdk=await loadBaidu();
 return new Promise((resolve,reject)=>{
  let completed=false;
  const timer=window.setTimeout(()=>finish(new Error('地图算路超时，原有路线已保留，请重试。')),30000);
  function finish(error?:Error,result?:any){if(completed)return;completed=true;clearTimeout(timer);if(error)reject(error);else resolve(result);}
  const search=new sdk[mode==='driving'?'DrivingRoute':mode==='cycling'?'RidingRoute':'WalkingRoute'](city,{onSearchComplete:(result:any)=>{
   try{
   if(search.getStatus()!==0||!result?.getNumPlans()){finish(new Error('百度地图未返回适合该出行方式的路线，请与 AI 调整行程或导航点。'));return;}
   const plan=result.getPlan(0),polyline:{lng:number;lat:number}[]=[];
   for(let i=0;i<plan.getNumRoutes();i++)for(const p of plan.getRoute(i).getPath())polyline.push({lng:p.lng,lat:p.lat});
   const distance_m=Number(plan.getDistance(false)),duration_s=Number(plan.getDuration(false));
   if(!polyline.length||(distance_m>0&&polyline.length<2)||!polyline.every(p=>Number.isFinite(p.lng)&&Number.isFinite(p.lat)&&Math.abs(p.lng)<=180&&Math.abs(p.lat)<=90)||!Number.isFinite(distance_m)||distance_m<0||!Number.isFinite(duration_s)||duration_s<0){finish(new Error('地图路线结果不完整，原有路线已保留。'));return;}
   finish(undefined,{distance_m,duration_s,polyline,steps:readRouteSteps(plan,mode)});
   }catch{finish(new Error('百度路线返回的数据无法读取，未保存不完整路线，请重试。'));}
  }});
  search.search(new sdk.Point(from.lng,from.lat),new sdk.Point(to.lng,to.lat));
 });
}

export function directDistance(from:Place,to:Place){
 const rad=Math.PI/180,dlat=(to.lat-from.lat)*rad,dlng=(to.lng-from.lng)*rad;
 const a=Math.sin(dlat/2)**2+Math.cos(from.lat*rad)*Math.cos(to.lat*rad)*Math.sin(dlng/2)**2;
 return 6371000*2*Math.atan2(Math.sqrt(a),Math.sqrt(Math.max(0,1-a)));
}
export async function walkingPlan(trip:Trip,onProgress?:(text:string)=>void,options:{allowPartial?:boolean;excludeIds?:string[];signal?:AbortSignal}={}):Promise<RouteInfo>{
 const mode=trip.travel_profile?.transport;
 if(!mode||!['walking','driving','cycling','mixed','taxi'].includes(mode))throw new Error('当前方式还不能计算真实道路路线，请保留草案并与 AI 确定可算路的衔接方案。');
 await abortable(loadBaidu(),options.signal);
 const stops=[...trip.stops].sort((a,b)=>a.original_order-b.original_order),legs:NonNullable<RouteInfo['legs']>=[],gaps:{stop_id:string;reason:string}[]=[];
 let previous=trip.origin.place||null;
 for(const [index,stop] of stops.entries()){
  checkTask(options.signal);
  const target=options.excludeIds?.includes(stop.id)?null:stop.place;
  if(!stop.confirmed||!target||!previous){
   gaps.push({stop_id:stop.id,reason:!target?'终点尚未可靠定位':!previous?'上一站或当天起点尚未定位':'景点尚未采用'});
   previous=stop.confirmed&&target?target:null;continue;
  }
  const suggested=mode==='mixed';
  let legMode:'walking'|'driving'|'cycling'=mode==='driving'||mode==='taxi'?'driving':mode==='cycling'?'cycling':suggested&&directDistance(previous,target)>2000?'driving':'walking';
  onProgress?.(`正在计算第 ${index+1}/${stops.length} 段：${previous.name} → ${target.name}`);
  try{
   let result=await abortable(travelLeg(previous,target,trip.city,legMode),options.signal);
   // Mixed travel is a recommendation, not a silently imposed fixed mode.
   if(suggested&&legMode==='walking'&&result.distance_m>3000){legMode='driving';result=await abortable(travelLeg(previous,target,trip.city,legMode),options.signal);}
   legs.push({from_uid:previous.uid,to_uid:target.uid,stop_id:stop.id,transport:legMode,
    intent:mode==='taxi'?'taxi':suggested&&legMode==='driving'?'road_transfer':legMode,
    selection_reason:suggested?'按点位间距推荐分段方式；机动车段仅为道路参考，可修改。':'按已确认的出行方式计算',...result});
  }catch(error){if(isCancelled(error))throw error;if(!options.allowPartial)throw error;gaps.push({stop_id:stop.id,reason:(error as Error).message});}
  previous=target;
 }
 if(gaps.length&&!options.allowPartial)throw new Error('部分路段的起终点未定位，无法生成完整路线。');
 if(!legs.length)throw new Error('尚未取得任何可显示的道路路段。'+(gaps[0]?.reason||'请检查地图响应。'));
 const distance_m=legs.reduce((sum,l)=>sum+l.distance_m,0),duration_s=legs.reduce((sum,l)=>sum+l.duration_s,0);
 return {provider:'baidu',transport:mode,complete:gaps.length===0,gaps,distance_m,duration_minutes:Math.round(duration_s/60),duration_s,legs,
  warning:(gaps.length?'当前只展示成功算出的路段，缺失路段未连线。':'')+(mode==='mixed'?'混合方案按路段推荐步行与机动车道路衔接；不是公交时刻或打车订单。':'')+'道路与耗时来自百度，开放情况需核验。'};
}
