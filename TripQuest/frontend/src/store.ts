import { defineStore } from "pinia";
import { ref } from "vue";
export interface UserProfile {name:string;bio:string;has_avatar:boolean;has_cover:boolean;revision:string}
export const defaultProfile:UserProfile={name:'慢慢出发的旅行者',bio:'以游客身份，收藏每一段小小的冒险。',has_avatar:false,has_cover:false,revision:''};
export function profileImageUrl(profile:UserProfile,kind:'avatar'|'cover'){
  return `/api/v1/profile/images/${kind}?v=${encodeURIComponent(profile.revision)}`;
}
export interface Place {provider:'baidu';uid:string;name:string;address:string;city:string;lng:number;lat:number;coord_type:'BD09LL'}
export interface OriginPlace {name:string;x:number;y:number;place?:Place|null}
export interface RouteStep {description:string;distance_m:number;position?:{lng:number;lat:number}|null}
export interface RouteInfo {suggested_transport?:boolean;complete?:boolean;gaps?:{stop_id:string;reason:string}[];transport?:string;provider?:'baidu'|'demo';distance_m:number;duration_minutes:number;duration_s?:number;warning:string;legs?:{transport?:string;intent?:string;selection_reason?:string;from_uid:string;to_uid:string;stop_id:string;distance_m:number;duration_s:number;polyline:{lng:number;lat:number}[];steps?:RouteStep[]}[]}
export interface Task {
  id: string;
  description: string;
  completed: boolean;
}
export interface Stop {
  navigation_manual?:boolean;
  navigation_reason?:string;
  navigation_evidence?:{run_id:string;provider:string;uid?:string;checked_at:string;map_calls:number};
  navigation_mode?:string;
  timing_source?: 'llm' | 'offline' | 'demo';
  place?:Place|null;
  day_number?: number;
  id: string;
  name: string;
  address: string;
  confirmed: boolean;
  status: "pending" | "completed" | "skipped";
  source_excerpt: string;
  original_order: number;
  plan_order: number;
  duration_minutes: number;
  order_locked: boolean;
  period: string | null;
  x: number;
  y: number;
  tasks: Task[];
}
export interface TripDay {
  day_number: number;
  title: string;
  city: string;
  summary: string;
  status: "draft" | "planned" | "active" | "finished";
  origin: OriginPlace;
  mode: string;
  route: RouteInfo | null;
}
export interface Trip {
  assumptions?:string[];
  travel_profile?:{transport_decision?:string;transport:string|null;children:boolean|null;child_ages?:string;pace?:string;mobility?:string;start_location?:string;start_from_first_stop?:boolean};
  review_changes?:string[];
  review_conversation_id?:string;
  days?: TripDay[];
  planner_mode?: string;
  warnings?: string[];
  conversation_id?: string;
  id: string;
  title: string;
  city: string;
  status: "draft" | "planned" | "active" | "finished";
  stops: Stop[];
  origin: OriginPlace;
  content: string;
  filename: string;
  mode: string;
  route: RouteInfo | null;
  created_at: string;
  updated_at: string;
  parse_notice?: string;
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api/v1" + path, {
      method,
      signal,
      headers:
        body instanceof FormData ? {} : { "Content-Type": "application/json" },
      body:
        body === undefined
          ? undefined
          : body instanceof FormData
            ? body
            : JSON.stringify(body),
    });
  } catch (error) {
    if(signal?.aborted)throw error;
    throw new Error("暂时连接不上本地服务，请确认后端已启动");
  }
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    if (response.status === 404 && path.includes('/journal') && result.detail === 'Not Found') {
      throw new Error('旅行手账服务尚未更新，请重启 TripQuest 后重试。');
    }
    throw new Error(
      result.error?.message ||
        (response.status === 422 ? "请检查填写的内容" : "操作暂未成功，请重试"),
    );
  }
  return response.json();
}
export const useTrips = defineStore("trips", () => {
  const trips = ref<Trip[]>([]),
    current = ref<Trip | null>(null),
    busy = ref(false),
    error = ref(""),
    toast = ref("");
  let dataEpoch=0;
  function forgetArchiveState(all:boolean,tripId?:string){
    dataEpoch++;trips.value=all?[]:trips.value.filter(t=>t.id!==tripId);
    if(all||current.value?.id===tripId)current.value=null;
    error.value="";toast.value="";
  }
  async function refresh() {
    const epoch=dataEpoch,result=await api<Trip[]>("/trips");
    if(epoch!==dataEpoch)return;
    trips.value=result;
    if (current.value)
      current.value =
        trips.value.find((t) => t.id === current.value?.id) || null;
  }
  async function act<T>(action: () => Promise<T>): Promise<T | undefined> {
    if (busy.value) return;
    busy.value = true;
    error.value = "";
    try {
      return await action();
    } catch (e) {
      error.value = (e as Error).message;
    } finally {
      busy.value = false;
    }
  }
  async function mutate(path: string, method = "POST", body?: unknown) {
    const epoch=dataEpoch,trip = await api<Trip>(path, method, body);
    if(epoch!==dataEpoch)return trip;
    current.value = trip;
    await refresh();
    return trip;
  }
  function notify(message: string) {
    toast.value = message;
    setTimeout(() => (toast.value = ""), 3500);
  }
  return { trips, current, busy, error, toast, refresh, act, mutate, notify, forgetArchiveState };
});
