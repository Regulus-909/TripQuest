import {abortable,checkTask,isCancelled} from './routeTask';
import {originText} from './routePreflight';
import type {MapAgentResult} from './mapAgent';
import type {Place,Trip} from '../store';
export interface ResolutionIssue {name:string;stop_id?:string;reason:string}
export interface ResolutionServices {
 agent?:(body:unknown,progress:(message:string)=>void)=>Promise<MapAgentResult>;
 queries?:(body:unknown)=>Promise<{queries:string[];city:string;reason?:string;question?:string}>;
 search?:(keyword:string,city:string)=>Promise<Place[]>;
 recommend?:(body:unknown)=>Promise<{place:Place|null;reason:string}>;
 commit:(body:unknown)=>Promise<Trip>;
}
export async function resolveDayNavigation(trip:Trip,day:number,services:ResolutionServices,progress:(message:string)=>void,signal?:AbortSignal,options:{keepLocated?:boolean}={}){
 const issues:ResolutionIssue[]=[],updates:{stop_id:string;source_name:string;place:Place;reason:string;verification_run_id?:string}[]=[];
 const transport=trip.travel_profile?.transport;
 let mapUnavailable=false;
 async function locate(body:Record<string,unknown>,name:string):Promise<MapAgentResult>{
  progress(`正在自动定位：${name}`);
  if(services.agent)return abortable(services.agent({day_number:day,...body},progress),signal);
  const {queries,search,recommend}=services;
  if(!queries||!search||!recommend)throw new Error('尚未接入地图核查工具');
  let failedQueries:string[]=[],candidates:Place[]=[];
  for(let attempt=0;attempt<2;attempt++){
   checkTask(signal);
   const query=await abortable(queries({day_number:day,...body,failed_queries:failedQueries,candidates}),signal);
   if(!query.queries.length)return {place:null,reason:[query.reason,query.question].filter(Boolean).join(' ')};
   progress(`正在定位：${name}（${query.city}）`);
   const fresh:Place[]=[];
   for(const keyword of query.queries){
    checkTask(signal);
    const found=await abortable(search(keyword,query.city),signal);
    for(const p of found)if(!fresh.some(q=>q.uid===p.uid&&q.lng===p.lng&&q.lat===p.lat))fresh.push(p);
   }
   const result=await abortable(recommend({day_number:day,...body,search_city:query.city,search_reason:query.reason||'',candidates:fresh.slice(0,24)}),signal);
   if(result.place)return {...result,reason:[query.reason,result.reason].filter(Boolean).join(' ').slice(0,1000)};
   if(attempt===1)return result;
   failedQueries=[...failedQueries,...query.queries];candidates=fresh.slice(0,24);
   progress(`正在请 AI 复核「${name}」的地区和检索名称…`);
  }
  return {place:null,reason:'尚未可靠定位，请与 AI 补充地点所在片区。'};
 }
 const stops=[...trip.stops].sort((a,b)=>a.original_order-b.original_order);
 for(const stop of stops){
  checkTask(signal);
  if(!stop.confirmed){issues.push({name:stop.name,stop_id:stop.id,reason:'该景点尚未确认是否保留。'});continue;}
  // A missing mode tag on a legacy user-selected POI is not a reason to ask again.
  const wrongWall=(stop.name||'').includes('城墙')&&stop.place?.name.includes('村');
  const fuzzy=/附近|一带|城墙下|墙下|暂定|或/.test(stop.name)&&!stop.navigation_evidence;
  if(stop.place&&(options.keepLocated||stop.navigation_manual||(!wrongWall&&!fuzzy&&(!stop.navigation_mode||stop.navigation_mode===transport))))continue;
  try{
   const result=await locate({stop_id:stop.id},stop.name);
   if(result.place)updates.push({stop_id:stop.id,source_name:stop.name,place:result.place,reason:result.reason,verification_run_id:result.verification_run_id});
   else issues.push({name:stop.name,stop_id:stop.id,reason:result.reason});
  }catch(error){
   if(isCancelled(error))throw error;
   const message=(error as Error).message;
   issues.push({name:stop.name,stop_id:stop.id,reason:message});
   if(/SDK|加载失败|连接不上|加载超时|地图服务暂不可用/.test(message)){
    mapUnavailable=true;
    for(const other of stops.slice(stops.indexOf(stop)+1))if(!other.place)issues.push({name:other.name,stop_id:other.id,reason:'地图连接尚未恢复，暂未定位。'});
    break;
   }
  }
 }
 let origin:Place|null=null,originRun:string|undefined;
 if(!trip.origin.place){
  if(mapUnavailable){issues.push({name:'当天起点',reason:'地图连接尚未恢复，暂未自动定位起点。'});}
  else if(trip.travel_profile?.start_from_first_stop){
   origin=updates.find(p=>p.stop_id===stops[0]?.id)?.place||stops[0]?.place||null;
   if(!origin)issues.push({name:'当天起点',reason:'第一站尚未可靠定位，无法作为路线起点。'});
  }else if(originText(trip)){
   try{const name=originText(trip);const result=await locate({origin_name:name},name);origin=result.place;originRun=result.verification_run_id;
    if(!origin)issues.push({name:'当天起点',reason:result.reason});
   }catch(error){if(isCancelled(error))throw error;issues.push({name:'当天起点',reason:(error as Error).message});}
  }else issues.push({name:'当天起点',reason:'请在 AI 对话补充出发酒店，或明确从第一站开始。'});
 }
 checkTask(signal);
 if(!updates.length&&!origin)return {trip:null,issues};
 progress('正在保存已自动匹配的导航点…');
 const updated=await abortable(services.commit({day_number:day,transport,expected_updated_at:trip.updated_at,stops:updates,origin,origin_verification_run_id:originRun}),signal);
 return {trip:updated,issues};
}
