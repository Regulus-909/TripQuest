import {abortable,checkTask,isCancelled} from './routeTask';
import type {MapToolCall} from './baidu';
import type {Place} from '../store';
export interface MapAgentResult {place:Place|null;reason:string;question?:string;verification_run_id?:string}
type AgentState=MapAgentResult&{run_id:string;status:'tool'|'done';call?:MapToolCall};
export async function runMapAgent(body:unknown,request:(path:string,body:unknown)=>Promise<AgentState>,
 execute:(call:MapToolCall,signal?:AbortSignal)=>Promise<{places:Place[]}>,progress:(text:string)=>void,signal?:AbortSignal):Promise<MapAgentResult>{
 let state=await abortable(request('/agent',body),signal);
 for(let step=0;step<10;step++){
  checkTask(signal);
  if(state.status==='done'&&state.place&&!state.verification_run_id)throw new Error('AI 返回的地点缺少地图核查记录，未采用位置。');
  if(state.status==='done')return {...state,reason:[state.reason,state.question].filter(Boolean).join(' ')};
  if(state.status!=='tool'||!state.call||!state.run_id)throw new Error('AI 地图工具返回了无效状态，未采用地点。');
  const call=state.call;
  progress(`${call.name==='verify_map_candidate'?'AI 正在回查地图位置':call.name==='search_nearby_places'?'AI 正在核查周边入口':'AI 正在搜索地图'}：${call.keyword}（${call.city}）`);
  let result:{places:Place[];error?:string};
  try{result=await abortable(execute(call,signal),signal);}
  catch(error){
   if(isCancelled(error))throw error;
   const message=(error as Error).message;
   if(/SDK|加载失败|连接不上|连接超时|地点搜索超时|地点检索失败/.test(message))throw new Error('百度地图服务暂不可用：'+message);
   result={places:[],error:message.slice(0,300)};
  }
  checkTask(signal);
  state=await abortable(request(`/agent/${encodeURIComponent(state.run_id)}/result`,{call_id:call.id,...result}),signal);
 }
 throw new Error('地图工具核查已到上限，当前地点仍未确认；其他已定位路段仍可继续计算。');
}
