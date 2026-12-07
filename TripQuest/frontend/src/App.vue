<script setup lang="ts">
import { computed, onMounted, ref, watch, nextTick, onBeforeUnmount } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  PhMapTrifold,
  PhSidebarSimple,
  PhUploadSimple,
  PhUser,
  PhPlus,
  PhMagnifyingGlass,
  PhCaretRight,
  PhCaretLeft,
  PhFootprints,
  PhFileText,
  PhCheck,
  PhX,
  PhPencilSimple,
  PhMapPin,
  PhClock,
  PhArrowCounterClockwise,
  PhDotsSixVertical,
  PhNavigationArrow,
  PhCopy,
  PhTree,
  PhSignpost,
  PhInfo,
  PhTrash,
  PhFlagPennant,
  PhBookmarkSimple,
  PhShieldCheck,
  PhQuestion,
  PhWarningCircle,
  PhCheckCircle,
  PhBookOpenText,
  PhLockSimple,
  PhChatCircleDots,
} from "@phosphor-icons/vue";
import MapView from "./components/MapView.vue";
import {browserMapEnabled,walkingPlan,searchPlaces,loadBaidu,executeMapTool} from './services/baidu';
import {resolveDayNavigation,type ResolutionIssue} from './services/navigationResolver';
import RouteGuide from './components/RouteGuide.vue';
import {abortable,isCancelled} from './services/routeTask';
import {runMapAgent} from './services/mapAgent';
import {missingOrigin} from './services/routePreflight';
import {shouldRecalculateAfterEdit} from './services/routeEdits';
import GuideWorkbench from "./components/GuideWorkbench.vue";
import TravelJournal from "./components/TravelJournal.vue";
import ProfileEditor from "./components/ProfileEditor.vue";
import DayTabs from "./components/DayTabs.vue";
import {archiveChangeKey,clearBrowserRecovery,type ArchiveChange} from './services/archiveState';
import { useTrips, api, defaultProfile, profileImageUrl, type UserProfile, type Trip, type Stop, type Place } from "./store";
const store = useTrips(),
  route = useRoute(),
  router = useRouter();
const page = computed(() => String(route.params.page || "trips"));
const search = ref(""),
  filter = ref("all"),
  selectedId = ref("");
interface PhotoHighlight {id:string;trip_id:string;caption:string}
const photoHighlights=ref<PhotoHighlight[]>([]);
const photoChangeKey='tripquest-photo-change';
const profileChangeKey='tripquest-profile-change';
const profile=ref<UserProfile>({...defaultProfile}),profileLoading=ref(true),profileLoaded=ref(false),profileBusy=ref(false),profileError=ref('');
const avatarImageFailed=ref(false),coverImageFailed=ref(false);
let profileLoad=0;
async function refreshProfile(){
 const request=++profileLoad;profileLoading.value=true;profileError.value='';
 try{const result=await api<UserProfile>('/profile');if(request===profileLoad){profile.value=result;profileLoaded.value=true;avatarImageFailed.value=false;coverImageFailed.value=false;}}
 catch(e){if(request===profileLoad)profileError.value=(e as Error).message;}
 finally{if(request===profileLoad)profileLoading.value=false;}
}
function profileSaved(result:UserProfile){
 profileLoad++;profile.value=result;profileLoaded.value=true;profileLoading.value=false;profileError.value='';avatarImageFailed.value=false;coverImageFailed.value=false;
 modal.value='';store.notify('个人资料已保存');
 try{localStorage.setItem(profileChangeKey,String(Date.now())+'-'+Math.random());}catch{/* The current page has already been updated. */}
}
let photoLoad=0;
async function refreshPhotoHighlights(){
 const request=++photoLoad;
 try{const photos=await api<PhotoHighlight[]>('/journal/photo-highlights');if(request===photoLoad)photoHighlights.value=photos;}
 catch{if(request===photoLoad)photoHighlights.value=[];}
}
function photoChanged(){
 void refreshPhotoHighlights();
 try{localStorage.setItem(photoChangeKey,String(Date.now())+'-'+Math.random());}catch{/* Photos are still refreshed in this tab. */}
}
function photoUrl(photo?:PhotoHighlight){return photo?`/api/v1/trips/${encodeURIComponent(photo.trip_id)}/journal/photos/${encodeURIComponent(photo.id)}`:'/assets/landscape.png';}
function photoFallback(event:Event){const image=event.target as HTMLImageElement;if(!image.src.endsWith('/assets/landscape.png'))image.src='/assets/landscape.png';}
onMounted(()=>{void refreshPhotoHighlights();void refreshProfile();});
const mapActionId = ref("");
const routeStepPoint=ref<{lng:number;lat:number}|null>(null);
const mapFullscreen=ref(false);
let previousBodyOverflow='';
function closeMapOnEscape(event:KeyboardEvent){if(event.key==='Escape'&&mapFullscreen.value&&!modal.value){event.preventDefault();mapFullscreen.value=false;}}
watch(mapFullscreen, value=>{
 if(value){previousBodyOverflow=document.body.style.overflow;document.body.style.overflow='hidden';}
 else document.body.style.overflow=previousBodyOverflow;
});
watch(page,()=>{mapFullscreen.value=false;mapActionId.value='';});
onMounted(()=>window.addEventListener('keydown',closeMapOnEscape));
onBeforeUnmount(()=>{window.removeEventListener('keydown',closeMapOnEscape);if(mapFullscreen.value)document.body.style.overflow=previousBodyOverflow;});
watch(selectedId,()=>routeStepPoint.value=null);
const routeProgress=ref(''),routeProblem=ref(''),routeIssues=ref<ResolutionIssue[]>([]);
let routeController:AbortController|null=null;
function cancelPlanning(){routeController?.abort();routeController=null;routeProgress.value='';routeProblem.value='';routeIssues.value=[];}
watch([()=>route.query.trip,()=>route.query.day],()=>{cancelPlanning();mapActionId.value='';});
watch(page, value=>{if(!['confirm','plan','explore'].includes(value))cancelPlanning();});
onBeforeUnmount(cancelPlanning);
const transportLabel=(mode?:string|null)=>({walking:'步行',driving:'驾车道路',cycling:'骑行',taxi:'打车道路参考',mixed:'混合出行'} as Record<string,string>)[mode||'']||'交通';
const modalElement = ref<HTMLElement>();
let previousFocus: HTMLElement | null = null;
function trapFocus(event: KeyboardEvent) {
  if (event.key !== "Tab") return;
  const nodes = modalElement.value?.querySelectorAll<HTMLElement>(
    'button:not(:disabled),input,select,[tabindex="0"]',
  );
  if (!nodes?.length) return;
  const first = nodes[0],
    last = nodes[nodes.length - 1];
  if (
    event.shiftKey &&
    (document.activeElement === first ||
      document.activeElement === modalElement.value)
  ) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}
const modal = ref(""),
  modalText = ref(""),
  editing = ref<Stop | null>(null),
  editName = ref(""),
  editAddress = ref(""),
  editDuration = ref(40),
  editPeriod = ref(""),
  editLocked = ref(false),
  originName = ref("");
watch(
  () => modal.value,
  async (value) => {
    if (value) {
      previousFocus = document.activeElement as HTMLElement;
      await nextTick();
      modalElement.value?.focus();
    } else previousFocus?.focus();
  },
);
const dayNumber = ref(Number(route.query.day) || 1);
const tripDays = computed(() => store.current?.days || []);
const chosenDay = computed(
  () =>
    tripDays.value.find((d) => d.day_number === dayNumber.value) ||
    tripDays.value[0],
);
const current = computed(() => {
  const trip = store.current;
  if (!trip || !trip.days?.length) return trip;
  const day = chosenDay.value!;
  return {
    ...trip,
    status: day.status,
    city: day.city,
    origin: day.origin,
    route: day.route,
    mode: day.mode,
    stops: trip.stops.filter((s) => (s.day_number || 1) === day.day_number),
  };
});
function switchDay(number: number) {
  if(number===dayNumber.value)return;
  cancelPlanning();
  dayNumber.value = number;
  selectedId.value = "";
  store.error = "";
  if (["confirm", "plan", "explore"].includes(page.value)) {
    const status = chosenDay.value?.status;
    go(
      status === "draft"
        ? "confirm"
        : status === "planned"
          ? "plan"
          : "explore",
    );
  } else router.replace({ query: { ...route.query, day: number } });
}
let routeLoad = 0;
watch(
  () => route.query.trip,
  async (id) => {
    const load = ++routeLoad;
    if (typeof id !== "string" || store.current?.id === id) return;
    try {
      const trip =
        store.trips.find((t) => t.id === id) ||
        (await api<Trip>("/trips/" + encodeURIComponent(id)));
      if (load !== routeLoad) return;
      store.current = trip;
      dayNumber.value = trip.days?.some(
        (d) => d.day_number === Number(route.query.day),
      )
        ? Number(route.query.day)
        : 1;
      selectedId.value = "";
      if (!store.trips.some((t) => t.id === id)) store.trips.unshift(trip);
    } catch (e) {
      if (load === routeLoad) store.error = (e as Error).message;
    }
  },
);
watch(
  () => route.query.day,
  (day) => {
    const number = Number(day) || 1;
    dayNumber.value =
      tripDays.value.length &&
      !tripDays.value.some((d) => d.day_number === number)
        ? 1
        : number;
    selectedId.value = "";
  },
);
const selected = computed(
  () =>
    current.value?.stops.find((s) => s.id === selectedId.value) ||
    current.value?.stops.find((s) => s.status === "pending") ||
    current.value?.stops[0],
);
const mapActionStop = computed(() => current.value?.stops.find(s => s.id === mapActionId.value));
const mapActionNeighbors = computed(()=>{
 const place=mapActionStop.value?.place;
 return place?current.value?.stops.filter(s=>s.place?.lng===place.lng&&s.place?.lat===place.lat)||[]:[];
});
function selectMapStop(id:string){
  selectedId.value=id;
  mapActionId.value=id;
}
const pending = computed(
  () => current.value?.stops.filter((s) => s.status === "pending").length || 0,
);
const completed = computed(
  () =>
    current.value?.stops.filter((s) => s.status === "completed").length || 0,
);
const skipped = computed(
  () => current.value?.stops.filter((s) => s.status === "skipped").length || 0,
);
const active = computed(() =>
  ["active", "finished"].includes(current.value?.status || ""),
);
const filtered = computed(() =>
  store.trips.filter(
    (t) =>
      (filter.value === "all" ||
        (filter.value === "active"
          ? ["active", "planned"].includes(t.status)
          : t.status === filter.value)) &&
      (t.title + t.city + t.stops.map((s) => s.name).join("")).includes(
        search.value,
      ),
  ),
);
const statusText = (status: string) =>
  ({ draft: "草稿", planned: "待出发", active: "进行中", finished: "已完成" })[
    status
  ] || status;
function go(path: string) {
  const navigation = router.push({
    path: "/" + path,
    query: store.current
      ? { trip: store.current.id, day: dayNumber.value }
      : {},
  });
  store.error = "";
  return navigation;
}
function startNewTrip() {
  store.error = "";
  router.push({ path: "/import", query: {} });
}
function choose(trip: Trip, day = 1) {
  store.current = trip;
  dayNumber.value = trip.days?.some((d) => d.day_number === day) ? day : 1;
  selectedId.value = "";
  router.replace({
    query: { ...route.query, trip: trip.id, day: dayNumber.value },
  });
}
function selectCard(trip: Trip) {
  if (window.matchMedia("(max-width:540px)").matches) openTrip(trip);
  else choose(trip);
}
function openCurrentTrip() {
  go(
    current.value?.status === "draft"
      ? "confirm"
      : current.value?.status === "planned"
        ? "plan"
        : "explore",
  );
}
function openTrip(trip: Trip) {
  choose(trip);
  openCurrentTrip();
}
const archiveAction=ref<Trip|null>(null),archiveBusy=ref(false);
function requestArchiveDelete(trip:Trip){archiveAction.value=trip;store.error='';modal.value='删除存档';}
function requestReset(){archiveAction.value=null;store.error='';modal.value='清空全部并重新测试';}
async function confirmArchiveAction(){
 if(archiveBusy.value)return;
 const target=archiveAction.value;
 archiveBusy.value=true;store.error='';cancelPlanning();
 try{
  const change=await api<ArchiveChange>(target?`/trips/${target.id}`:'/local-data','DELETE');
  clearBrowserRecovery(change);
  void refreshPhotoHighlights();
  selectedId.value='';routeStepPoint.value=null;search.value='';filter.value='all';
  store.forgetArchiveState(!target,target?.id);
  if(target)await store.refresh();
  modal.value='';archiveAction.value=null;
  await router.replace({path:target?'/trips':'/import',query:{}});
  store.notify(target?'存档及关联对话已删除':'已清空，可以重新上传攻略开始测试');
 }catch(error){store.error=(error as Error).message;}finally{archiveBusy.value=false;}
}
function syncArchiveChange(event:StorageEvent){
 if(event.key===profileChangeKey){void refreshProfile();return;}
 if(event.key===photoChangeKey){void refreshPhotoHighlights();return;}
 if(event.key!==archiveChangeKey||!event.newValue)return;
 try{
  const change=JSON.parse(event.newValue) as ArchiveChange;
  const invalid=change.all||change.trip_id===route.query.trip||change.conversation_ids.includes(String(route.query.conversation||''));
  if(invalid){cancelPlanning();const target=new URL(location.href);target.hash=change.all?'/import':'/trips';target.search='';location.replace(target.toString());location.reload();}
  else{void refreshPhotoHighlights();store.refresh().catch(error=>store.error=(error as Error).message);}
 }catch{/* Ignore a malformed event instead of interrupting the current view. */}
}
onMounted(()=>window.addEventListener('storage',syncArchiveChange));
onBeforeUnmount(()=>window.removeEventListener('storage',syncArchiveChange));
function showText(title: string, text: string) {
  modal.value = title;
  modalText.value = text;
}
function source(stop?: Stop) {
  showText(
    current.value?.conversation_id ? "对话记录与建议" : "攻略原文",
    (stop ? stop.source_excerpt : current.value?.content) ||
      "这是手动添加的地点，没有关联原文。",
  );
}
function count(trip: Trip, status: string) {
  return trip.stops.filter((s) => s.status === status).length;
}
onMounted(() =>
  store.act(async () => {
    await store.refresh();
    const saved =
      store.trips.find((t) => t.id === route.query.trip) || store.trips[0];
    if (saved) choose(saved, Number(route.query.day) || 1);
  }),
);
async function fromGuide(trip: Trip) {
  const resume=Number(route.query.resume_day)||0;
  store.current=trip;dayNumber.value=trip.days?.some(d=>d.day_number===resume)?resume:1;selectedId.value='';
  await router.replace({path:'/confirm',query:{trip:trip.id,day:dayNumber.value}});
  if(resume){await nextTick();await plan();}
}
const editCandidates=ref<Place[]>([]), editPlace=ref<Place|null>(null);
const editSearchBusy=ref(false), editSearchError=ref('');
let editSearch: AbortController|null=null;
function resetEditSearch() {
  editSearch?.abort();
  editSearch=null;
  editCandidates.value=[];
  editPlace.value=null;
  editSearchError.value='';
  editSearchBusy.value=false;
}
watch([editName,editAddress,modal,dayNumber],resetEditSearch);
onBeforeUnmount(resetEditSearch);

async function searchEditedPlace() {
  const trip=current.value, keyword=editAddress.value.trim()||editName.value.trim();
  if (!trip || !keyword || editSearchBusy.value) return;
  resetEditSearch();
  const controller=new AbortController();
  editSearch=controller;
  editSearchBusy.value=true;
  try {
    const candidates=await searchPlaces(keyword,trip.city,{signal:controller.signal,fresh:true});
    if(controller.signal.aborted)return;
    editCandidates.value=candidates;
    if(!candidates.length)editSearchError.value='没有匹配地点，请换一个更具体的名称或地址。';
  } catch(error) {
    if(!controller.signal.aborted)editSearchError.value=(error as Error).message;
  } finally {
    if(editSearch===controller){editSearch=null;editSearchBusy.value=false;}
  }
}

function edit(stop?: Stop) {
  editing.value = stop || null;
  editName.value = stop?.name || "";
  editAddress.value = stop?.address || "";
  editDuration.value = stop?.duration_minutes || 40;
  editPeriod.value = stop?.period || "";
  editLocked.value = stop?.order_locked || false;
  modal.value = "编辑地点";
}
async function applyMapEdit(action: (trip: Trip, day: number) => Promise<Trip>) {
  if (!current.value || store.busy) return;
  const before = current.value, number = dayNumber.value, editPage = page.value;
  const saved = await store.act(() => action(before, number));
  const after = current.value;
  if (!saved || !after || after.id !== before.id || after.updated_at !== saved.updated_at
      || dayNumber.value !== number || page.value !== editPage) return;
  if (shouldRecalculateAfterEdit(before, after)) {
    routeStepPoint.value = null;
    await plan('original', true);
  }
}
async function saveStop() {
  const name = editName.value.trim(), stop = editing.value, picked = editPlace.value;
  if (!name) return;
  await applyMapEdit(async (trip, number) => {
    const saved = await store.mutate(
      `/trips/${trip.id}/stops${stop ? "/" + stop.id : ""}`,
      stop ? "PATCH" : "POST",
      {
        day_number: number,
        name,
        address: picked?.address || editAddress.value.trim(),
        ...(picked ? {place:picked,navigation_manual:true,navigation_reason:'由你在百度地图候选中选定'} : {}),
        duration_minutes: editDuration.value,
        period: editPeriod.value || null,
        order_locked: editLocked.value,
        confirmed: true,
      },
    );
    modal.value = "";
    store.notify("地点已保存并确认");
    return saved;
  });
}
async function confirm(stop: Stop) {
  await applyMapEdit(trip =>
    store.mutate(`/trips/${trip.id}/stops/${stop.id}`, "PATCH", {
      name: stop.name,
      confirmed: true,
    }),
  );
}
async function remove(stop: Stop) {
  await applyMapEdit(trip =>
    store.mutate(`/trips/${trip.id}/stops/${stop.id}`, "DELETE"),
  );
}
function displayRouteGap(trip:Trip,gap:{stop_id:string;reason:string}):ResolutionIssue{
 const ordered=[...trip.stops].sort((a,b)=>a.original_order-b.original_order);
 const index=ordered.findIndex(s=>s.id===gap.stop_id),stop=ordered[index];
 const generic=/^该路段尚未完成定位或算路$/.test(gap.reason);
 if(generic&&index===0&&!trip.origin.place&&stop?.place)
  return {name:'当天起点',reason:`${stop.name}已定位，但出发地点尚未设置，需要知道从哪里出发。`};
 if(generic&&stop&&!stop.place)return {name:stop.name,stop_id:gap.stop_id,reason:'这个地点尚未可靠定位。'};
 if(generic&&index>0&&!ordered[index-1]?.place)return {name:stop?.name||'地点',stop_id:gap.stop_id,reason:'上一站尚未可靠定位，暂时无法计算这一段。'};
 return {name:stop?.name||'地点',stop_id:gap.stop_id,reason:gap.reason};
}
function actionableRoutingIssues(issues:ResolutionIssue[]){
 return issues.filter(issue=>!/SDK|网络|连接不上|连接超时|检索超时|算路超时|权限|配额|服务暂不可用|模型.*失败|模型.*未配置/.test(issue.reason));
}
async function openRoutingReview(trip:Trip,day:number,issues:ResolutionIssue[],signal?:AbortSignal){
 const meaningful=actionableRoutingIssues(issues);
 if(!meaningful.length)return false;
 const questions=meaningful.map(issue=>`${issue.name}：${issue.reason}`).join('\n').slice(0,3000);
 const convo=await api<{id:string}>(`/trips/${trip.id}/routing-review`,'POST',{day_number:day,questions},signal);
 await router.replace({path:'/import',query:{trip:trip.id,conversation:convo.id,resume_day:day}});
 return true;
}
async function reviewRoutingIssues(){
 if(!current.value||store.busy)return;
 const trip=current.value,issues=routeIssues.value.length?routeIssues.value:(trip.route?.gaps||[]).map(g=>displayRouteGap(trip,g));
 await store.act(async()=>{if(!await openRoutingReview(trip,dayNumber.value,issues))store.error='当前问题需要先恢复地图服务，重试后才能继续核查。';});
}

async function plan(_mode = "original", afterEdit = false) {
 if(!current.value||store.busy||current.value.status==='active'||current.value.status==='finished')return;
 const snapshot=current.value,number=dayNumber.value,controller=new AbortController();
 routeController=controller;
 const task=<T,>(work:Promise<T>)=>abortable(work,controller.signal);
 const progress=(message:string)=>{if(!controller.signal.aborted)routeProgress.value=message;};
 routeProblem.value='';routeIssues.value=[];
 await store.act(async()=>{
  try{
   if(missingOrigin(snapshot)){
    if(afterEdit)throw new Error('请先设置当天起点，再生成路线。');
    routeProgress.value='正在检查出发地点…';
    await openRoutingReview(snapshot,number,[{name:'当天起点',reason:'当天出发地点尚未明确，无法计算第一段路线。请询问实际出发地；如果用户希望从第一站开始，应记录用户的明确选择。'}],controller.signal);
    return;
   }
   if(!browserMapEnabled)throw new Error('请先配置百度地图浏览器端 AK，再生成真实路线。');
   const routeMode=snapshot.travel_profile?.transport||'mixed';
   const operational={...snapshot,travel_profile:{...snapshot.travel_profile,transport:routeMode,children:snapshot.travel_profile?.children??null}};
   if(routeMode==='transit')throw new Error('公交换乘线路尚未接入；不会把公交伪装成驾车或步行路线。');
   routeProgress.value=afterEdit?'地图已修改，正在重新计算当天路线…':'正在连接百度地图服务…';
   await task(loadBaidu());
   routeProgress.value='正在自动匹配导航点…';
   const prefix=`/trips/${snapshot.id}/navigation`;
   const resolution=await task(resolveDayNavigation(operational,number,{
    agent:(body,report)=>runMapAgent({...body as object,route_transport:routeMode},(path,payload)=>api(prefix+path,'POST',payload,controller.signal),executeMapTool,report,controller.signal),commit:body=>api<Trip>(prefix+'/resolve','POST',body,controller.signal)
   },progress,controller.signal,{keepLocated:afterEdit}));
   routeIssues.value=resolution.issues;
   const updated=resolution.trip;
   if(updated)store.current=updated;
   const day=updated?.days?.find(d=>d.day_number===number);
   const prepared=updated?{...updated,...(day?{origin:day.origin,city:day.city,route:day.route}:{}),stops:updated.stops.filter(s=>(s.day_number||1)===number)}:snapshot;
   let route;
   try{route=await task(walkingPlan({...prepared,travel_profile:operational.travel_profile},progress,{allowPartial:true,excludeIds:resolution.issues.flatMap(i=>i.stop_id?[i.stop_id]:[]),signal:controller.signal}));}
   catch(error){
    if(isCancelled(error))throw error;
    if(!afterEdit&&resolution.issues.length&&await openRoutingReview(prepared,number,resolution.issues,controller.signal))return;
    throw error;
   }
   route.gaps=(route.gaps||[]).map(g=>({...g,reason:(resolution.issues.find(i=>i.stop_id===g.stop_id)?.reason||g.reason).slice(0,600)}));
   routeProgress.value='道路路线已返回，正在保存与绘制…';
   const saved=await task(api<Trip>(`/trips/${snapshot.id}/plan/browser`,'POST',{day_number:number,expected_updated_at:prepared.updated_at,transport:route.transport,legs:route.legs,partial:!route.complete,gaps:route.gaps},controller.signal));
   if(store.current?.id===snapshot.id)store.current=saved;store.trips=store.trips.map(t=>t.id===saved.id?saved:t);
   if(!route.complete){
    const issues=(route.gaps||[]).map(g=>displayRouteGap(prepared,g));
    const originIssues=resolution.issues.filter(i=>!i.stop_id);
    const first=[...prepared.stops].sort((a,b)=>a.original_order-b.original_order)[0];
    routeIssues.value=[...originIssues,...issues.filter(i=>!(originIssues.length&&i.stop_id===first?.id&&/起点|上一站/.test(i.reason)))];
    if(!afterEdit&&await openRoutingReview(saved,number,routeIssues.value,controller.signal))return;
    routeProblem.value='部分道路未算出，请查看具体原因并重试；已有道路已保留。';
   }
   if(afterEdit&&route.complete)store.notify('当天路线已重新计算');
   if(current.value?.id===snapshot.id&&dayNumber.value===number&&['confirm','plan'].includes(page.value))await go('plan');
  }catch(error){if(!isCancelled(error)){routeProblem.value=(afterEdit?'地点已保存，重算未完成：':'')+(error as Error).message;if(!afterEdit)throw error;}}finally{if(routeController===controller){routeController=null;routeProgress.value='';}}
 });
}

async function start() {
  if(current.value?.route?.provider!=='baidu'||current.value.route.complete===false){store.error='请先完成真实路线，当前不能把未完成路线当成完整旅程开始。';return;}
  await store.act(async () => {
    await store.mutate(`/trips/${current.value!.id}/start`, "POST", {
      day_number: dayNumber.value,
    });
    selectedId.value = "";
    await go("explore");
  });
}
async function startFromMap(){
  const id=mapActionId.value;
  await start();
  if(page.value==='explore'&&active.value&&current.value?.stops.some(s=>s.id===id))selectMapStop(id);
}
async function status(stop: Stop, newStatus: string, force = false) {
  if (
    newStatus === "completed" &&
    !force &&
    stop.tasks.some((t) => !t.completed)
  ) {
    modal.value = "确认打卡";
    return;
  }
  await store.act(async () => {
    await store.mutate(
      `/trips/${current.value!.id}/stops/${stop.id}/status`,
      "PATCH",
      { status: newStatus },
    );
    selectedId.value = stop.id;
    modal.value = "";
    store.notify(
      newStatus === "completed"
        ? "这一站的风景，已好好收藏"
        : newStatus === "skipped"
          ? "已跳过，可以随时恢复"
          : "已恢复为待完成",
    );
  });
}
async function task(id: string, value: boolean) {
  await store.act(() =>
    store.mutate(`/trips/${current.value!.id}/tasks/${id}`, "PATCH", {
      completed: value,
    }),
  );
}
async function saveOrigin() {
 const name=originName.value.trim();
 if(!name)return;
 await applyMapEdit(async(trip,day)=>{
  if(name===trip.origin.name){modal.value='';return trip;}
  let place:Place|null=null;
  if(browserMapEnabled){
   const body={day_number:day,origin_name:name,route_transport:trip.travel_profile?.transport||'mixed'},prefix=`/trips/${trip.id}/navigation`;
   const query=await api<{queries:string[];city:string}>(prefix+'/queries','POST',body),candidates:Place[]=[];
   for(const keyword of query.queries)candidates.push(...await searchPlaces(keyword,query.city));
   const result=await api<{place:Place|null;reason:string}>(prefix+'/recommend','POST',{...body,candidates:candidates.slice(0,24)});
   place=result.place;if(!place)throw new Error(result.reason||'起点尚未可靠定位，原位置已保留。');
  }
  const saved=await store.mutate(`/trips/${trip.id}/origin`,'PUT',{name,day_number:day,place});
  modal.value='';
  store.notify('起点已保存');
  return saved;
 });
}

async function copyAddress() {
  try {
    await navigator.clipboard.writeText(
      selected.value?.address || selected.value?.name || "",
    );
    store.notify("地址已复制");
  } catch {
    showText("地点地址", selected.value?.address || selected.value?.name || "");
  }
}
</script>

<template>
  <div class="app-shell" :class="'view-' + page">
    <header class="topbar" :inert="mapFullscreen">
      <button class="brand" @click="go('trips')">
        <PhFootprints weight="duotone" :size="32" /><span
          >寻遥<small>TripQuest</small></span
        >
      </button>
      <nav aria-label="主导航">
        <button
          :class="{
            on: ['trips', 'confirm', 'plan', 'explore'].includes(page),
          }"
          @click="go('trips')"
        >
          <PhMapTrifold />我的旅程</button
        ><button :class="{ on: page === 'import' }" @click="go('import')">
          <PhUploadSimple />主线工作台</button
        ><button :class="{ on: page === 'profile' }" @click="go('profile')">
          <PhUser />我的
        </button>
      </nav>
      <span class="local-label"><PhTree weight="duotone" />旅行手账</span>
    </header>

    <main>
      <div v-if="store.error" class="error-banner" role="alert">
        <PhWarningCircle :size="22" /><span>{{ store.error }}</span
        ><button @click="store.error = ''" aria-label="关闭错误">
          <PhX />
        </button>
      </div>
      <template v-if="page === 'trips'">
        <section class="hero">
          <img
            :src="photoUrl(photoHighlights[0])"
            :alt="photoHighlights[0]?.caption || (photoHighlights[0] ? '旅行照片' : '湖畔小路、青山与暖阳的旅行插画')"
            @error="photoFallback"
          />
          <div class="hero-copy">
            <span class="eyebrow">YOUR LITTLE ADVENTURES</span>
            <h1>人生可以有许多体验</h1>
            <p>去看更多风景，遇见更多的人</p>
            <button class="primary" @click="startNewTrip">
              <PhPlus />开启一段新旅程
            </button>
          </div>
          <span class="hero-note">不赶路，去感受路</span>
        </section>
        <section class="journeys-head">
          <div>
            <span class="eyebrow">MY JOURNEYS</span>
            <h2>
              我的旅行手账 <span class="count">{{ store.trips.length }}</span>
            </h2>
          </div>
          <label class="search"
            ><PhMagnifyingGlass /><input
              v-model="search"
              placeholder="搜索旅程或地点"
              aria-label="搜索旅程或地点" /><button
              v-if="search"
              @click="search = ''"
              aria-label="清除搜索"
            >
              <PhX /></button
          ></label>
        </section>
        <div class="filter-row">
          <div class="filters">
            <button
              v-for="f in [
                ['all', '全部旅程'],
                ['active', '进行中'],
                ['finished', '已完成'],
                ['draft', '草稿'],
              ]"
              :key="f[0]"
              :class="{ on: filter === f[0] }"
              @click="filter = f[0]"
            >
              {{ f[1] }}
            </button>
          </div>
          <button class="reset-data" :disabled="archiveBusy" @click="requestReset"><PhArrowCounterClockwise/>清空全部并重新测试</button>
        </div>
        <div class="journeys-grid">
          <section class="trip-list">
            <div v-for="trip in filtered" :key="trip.id" class="trip-entry">
            <button
              class="trip-card"
              :class="{ selected: current?.id === trip.id }"
              @click="selectCard(trip)"
            >
              <div class="trip-thumb">
                <img src="/assets/map.png" alt="旅程地图预览" /><PhMapPin
                  weight="fill"
                />
              </div>
              <div class="trip-info">
                <span class="trip-city">{{ trip.city }}</span>
                <h3>{{ trip.title }}</h3>
                <p>
                  {{ trip.days?.length || 1 }} 天 · 共
                  {{ trip.stops.length }} 站 <span>·</span> 已打卡
                  {{ count(trip, "completed") }} <span>·</span> 已跳过
                  {{ count(trip, "skipped") }}
                </p>
                <span class="badge" :class="trip.status">{{
                  statusText(trip.status)
                }}</span>
              </div>
              <PhCaretRight class="card-chevron" />
            </button>
            <button class="delete-archive" :disabled="archiveBusy" :aria-label="`删除存档《${trip.title}》`" @click="requestArchiveDelete(trip)"><PhTrash/>删除</button>
            </div>
            <div v-if="!filtered.length" class="empty">
              <PhSignpost :size="42" />
              <h3>
                {{ search ? "没有找到这段旅程" : "第一段旅程，还等着你出发" }}
              </h3>
              <p>换个关键词，或者带上一份新攻略。</p>
              <button class="outline" @click="startNewTrip">
                导入一份攻略
              </button>
            </div>
            <button class="new-trip-card" @click="startNewTrip">
              <PhPlus />再收藏一段风景
            </button>
          </section>
          <aside v-if="current" class="detail-card">
            <div class="section-title">
              <h3>{{ current.title }}</h3>
              <span class="badge" :class="current.status">{{
                statusText(current.status)
              }}</span>
            </div>
            <DayTabs
              :days="tripDays"
              :selected="dayNumber"
              @select="switchDay"
            /><MapView
              :trip="current"
              compact
              @select="
                (id) => {
                  selectedId = id;
                  openCurrentTrip();
                }
              "
            />
            <div class="detail-progress">
              <span>已打卡 {{ completed }}</span
              ><span>已跳过 {{ skipped }}</span
              ><span>待完成 {{ pending }}</span>
            </div>
            <div class="mini-stops">
              <div v-for="s in current.stops" :key="s.id">
                <span class="stop-state" :class="s.status"
                  ><PhCheck v-if="s.status === 'completed'" /><PhX
                    v-else-if="s.status === 'skipped'" /><PhMapPin
                    v-else
                    weight="fill" /></span
                ><span
                  >{{ s.name
                  }}<small
                    >{{ s.tasks.length }} 项体验 ·
                    {{
                      s.status === "completed"
                        ? "景点已打卡"
                        : s.status === "skipped"
                          ? "景点已跳过"
                          : "等你发现"
                    }}</small
                  ></span
                ><button
                  v-if="s.status !== 'pending'"
                  class="text-button"
                  @click="status(s, 'pending')"
                >
                  撤销
                </button>
              </div>
            </div>
            <button class="primary wide" @click="openCurrentTrip()">
              <PhNavigationArrow weight="fill" />{{
                current.status === "draft"
                  ? "继续编辑旅程"
                  : current.status === "finished"
                    ? "回看这段旅程"
                    : "继续这段旅行"
              }}
            </button>
          </aside>
        </div>
      </template>

      <template v-else-if="page === 'import'">
        <GuideWorkbench @created="fromGuide" />
      </template>

      <template
        v-else-if="['confirm', 'plan', 'explore'].includes(page) && current"
      >
        <div v-show="!mapFullscreen" class="workspace-heading">
          <div>
            <button class="back-link" @click="go('trips')">
              <PhCaretLeft />我的旅程
            </button>
            <h1>{{ current.title }}</h1>
            <p>
              {{ current.city }} <span>·</span> 共 {{ tripDays.length || 1 }} 天
              <span>·</span> 当天 {{ current.stops.length }} 处小发现
              <span>·</span>
              {{
                active
                  ? "旅行的意义，藏在每一站里"
                  : "把路线安排好，然后慢慢出发"
              }}
            </p>
          </div>
          <span class="demo-pill"><PhInfo />{{browserMapEnabled?'百度地图 · 配置完成':'百度地图 · 待配置'}}</span>
        </div>
        <DayTabs v-show="!mapFullscreen" :days="tripDays" :selected="dayNumber" @select="switchDay" />
        <section v-if="routeIssues.length" v-show="!mapFullscreen" class="route-problem" role="status"><strong>AI 暂未可靠定位的地点</strong><p v-for="issue in routeIssues" :key="issue.stop_id||issue.name">{{issue.name}}：{{issue.reason}}</p><button class="text-button" :disabled="store.busy" @click="reviewRoutingIssues">和 AI 继续完善路线</button></section>
        <div v-if="chosenDay && tripDays.length > 1" v-show="!mapFullscreen" class="daily-summary">
          <strong>第 {{ dayNumber }} 天 · {{ chosenDay.title }}</strong>
          <p>{{ chosenDay.summary }}</p>
        </div>
        <details v-if="store.current?.warnings?.length" v-show="!mapFullscreen" class="plan-warnings">
          <summary>行程提醒 · {{ store.current.warnings.length }} 条</summary>
          <p v-for="warning in store.current.warnings" :key="warning">
            {{ warning.replaceAll("duration_minutes", "停留时长") }}
          </p>
        </details>
        <div v-if="!active" v-show="!mapFullscreen" class="steps">
          <span class="done"><PhCheck />准备行程</span><i></i
          ><span :class="page === 'confirm' ? 'current' : 'done'"
            >{{ page === "confirm" ? "2" : "✓" }} 核对地点</span
          ><i></i><span :class="{ current: page === 'plan' }">3 规划路线</span>
        </div>
        <div class="workspace" :class="{'fullscreen-map':mapFullscreen}">
          <section id="navigation-sidebar" v-show="!mapFullscreen" class="workspace-panel">
            <template v-if="page === 'confirm'"
              ><div class="panel-heading">
                <span class="eyebrow">MAKE IT YOURS</span>
                <h2>核对你的旅行地点</h2>
                <p>
                  识别到 {{ current.stops.length }} 个地点 ·
                  {{ current.stops.filter((s) => !s.confirmed).length }}
                  个待确认
                </p>
              </div>
              <div class="notice">
                <PhInfo /><span
                  >{{
                    current.parse_notice ||
                    "示例地点和地址仅用于体验，请逐一核对。"
                  }}
                  {{browserMapEnabled?'已标记地点会复用；系统自动匹配道路并绘制路线。':'请配置百度地图浏览器端 AK。'}}</span
                >
              </div>
              <div class="confirm-list">
                <article
                  v-for="(s, i) in current.stops"
                  :key="s.id"
                  class="confirm-card"
                  :class="{picked:selected?.id===s.id}"
                >
                  <div class="stop-title">
                    <span class="number">{{ i + 1 }}</span>
                    <h3><button class="stop-name" @click="selectedId=s.id" :aria-label="`查看${s.name}路线`">{{ s.name }}</button></h3>
                    <span
                      class="badge"
                      :class="s.confirmed ? 'finished' : 'draft'"
                      >{{ s.confirmed ? "已确认" : "待确认" }}</span
                    ><button @click="edit(s)" :aria-label="`编辑${s.name}`">
                      <PhPencilSimple />
                    </button>
                  </div>
                  <p>
                    {{ s.address || "尚未填写地址" }} · 停留
                    {{ s.duration_minutes }} 分钟
                  </p>
                  <p v-if="s.navigation_reason" class="tiny-note">导航位置：{{s.place?.name}} · {{s.navigation_reason}}</p>
                  <div class="stop-tools">
                    <button class="text-button" @click="source(s)">
                      <PhFileText />{{
                        current.conversation_id ? "查看建议" : "查看原文"
                      }}</button
                    ><button
                      v-if="!s.confirmed"
                      class="text-button green"
                      @click="confirm(s)"
                    >
                      确认地点</button
                    ><button
                      class="icon-small"
                      @click="remove(s)"
                      :aria-label="`删除${s.name}`"
                    >
                      <PhTrash />
                    </button>
                  </div>
                </article>
              </div>
              <button
                class="add-stop"
                :disabled="current.stops.length >= 8 || store.busy"
                @click="edit()"
              >
                <PhPlus />手动添加地点
              </button>
              <div class="panel-bottom">
                <button
                  class="primary wide"
                  :disabled="
                    store.busy ||
                    current.stops.length < 1 ||
                    current.stops.some((s) => !s.confirmed)
                  "
                  @click="plan()"
                >
                  {{store.busy?'正在生成道路路线…':'生成当天道路路线'}}</button>
                <p v-if="routeProgress" class="route-progress" role="status">{{routeProgress}}</p><p v-if="routeProblem" class="route-problem" role="alert">{{routeProblem}}</p><small>请确认当天 1–8 个地点后继续</small>
              </div></template
            >
            <template v-else-if="page === 'plan'"
              ><div class="panel-heading">
                <span class="eyebrow">YOUR WAY TO WANDER</span>
                <h2>沿着喜欢的方向走</h2>
                <p>一个起点，几处风景，一段属于你的时光。</p>
              </div>
              <button
                class="origin-input"
                @click="
                  originName = current.origin.name;
                  modal = '设置起点';
                "
              >
                <PhFlagPennant /><span>起点 · {{ current.origin.name }}</span
                ><PhPencilSimple />
              </button>
              <div class="mode-switch">
                <button
                  :class="{ on: current.mode === 'original' }"
                  :disabled="store.busy"
                  @click="plan('original')"
                >
                  {{
                    current.conversation_id ? "初始顺序" : "原攻略顺序"
                  }}</button
                ><button
                  :class="{ on: current.mode === 'optimized' }"
                  :disabled="store.busy||browserMapEnabled"
                  @click="plan('optimized')"
                >
                  <PhPath />优化步行
                </button>
              </div>
              <div class="list-label">
                <strong>旅程顺序</strong
                ><button class="text-button" @click="go('confirm')">
                  编辑地点
                </button>
              </div>
              <div class="plan-stops">
                <div
                  v-for="(s, i) in current.stops"
                  :key="s.id"
                  class="plan-stop"
                  :class="{ picked: selected?.id === s.id }"
                  @click="selectMapStop(s.id)"
                >
                  <PhLockSimple v-if="s.order_locked" /><PhDotsSixVertical
                    v-else
                  /><span class="number green-number">{{ i + 1 }}</span>
                  <div>
                    <h3>{{ s.name }}</h3>
                    <p>{{ s.address || "手动地点 · 未填写地址" }}</p>
                    <button class="text-button" @click.stop="source(s)">
                      查看来源 <PhCaretRight />
                    </button>
                  </div>
                  <span class="badge finished">已确认</span>
                </div>
              </div>
              <p v-if="routeProgress" class="route-progress" role="status">{{routeProgress}}</p><p v-if="routeProblem" class="route-problem" role="alert">{{routeProblem}}</p>
              <section v-if="current.route?.provider==='baidu'" class="road-segments" aria-label="道路路线分段"><h3>{{current.route.complete===false?'已计算路段（尚未完整）':'当天道路路线'}}</h3><article v-for="leg in current.route.legs" :key="leg.stop_id" :class="{chosen:selectedId===leg.stop_id}"><button @click="selectedId=leg.stop_id"><strong>{{current.stops.find(s=>s.id===leg.stop_id)?.name}}</strong><small>{{leg.intent==='road_transfer'?'机动车道路衔接参考':transportLabel(leg.transport||current.route.transport)}} · {{(leg.distance_m/1000).toFixed(2)}} km · 约 {{Math.round(leg.duration_s/60)}} 分钟</small></button></article><p>{{current.route.warning}}</p><ul v-if="current.route.gaps?.length"><li v-for="gap in current.route.gaps" :key="gap.stop_id">{{displayRouteGap(current,gap).name}}：{{displayRouteGap(current,gap).reason}}</li></ul><button v-if="current.route.complete===false && current.route.gaps?.length" class="text-button" :disabled="store.busy" @click="reviewRoutingIssues">和 AI 继续完善路线</button></section>

              <div class="route-summary">
                <PhFootprints :size="25" />
                <div>
                  <strong
                    >{{current.route?.provider==='baidu'?transportLabel(current.route.transport):'路线待生成'}}
                    {{ ((current.route?.distance_m || 0) / 1000).toFixed(1) }}
                    km · 约 {{ current.route?.duration_minutes }} 分钟</strong
                  ><small>{{current.route?.provider==='baidu'?'距离与折线来自百度道路算路；仅计入已完成路段':'生成后显示百度返回的实际道路距离'}}</small>
                </div>
              </div>
              <button
                class="primary wide"
                :disabled="store.busy || !current.route || (current.route.provider!=='baidu'||current.route.complete===false)"
                @click="start"
              >
                <PhNavigationArrow weight="fill" />开始当天旅程
              </button></template
            >
            <template v-else
              ><div class="panel-heading">
                <span class="eyebrow">{{
                  current.status === "finished"
                    ? "A MEMORY TO KEEP"
                    : "ENJOY THE LITTLE THINGS"
                }}</span>
                <h2>
                  {{
                    current.status === "finished"
                      ? "把这段风景，好好留住"
                      : "旅行进行中"
                  }}
                </h2>
                <p>
                  当天已打卡 {{ completed }} · 已跳过 {{ skipped }} · 待完成
                  {{ pending }}
                </p>
                <div class="progress-track">
                  <span
                    :style="{
                      width:
                        ((completed + skipped) /
                          Math.max(1, current.stops.length)) *
                          100 +
                        '%',
                    }"
                  ></span>
                </div>
              </div>
              <div class="travel-stop-tabs">
                <button
                  v-for="(s, i) in current.stops"
                  :key="s.id"
                  :class="[s.status, { on: selected?.id === s.id }]"
                  @click="selectMapStop(s.id)"
                  :aria-label="`选择${s.name}`"
                >
                  <PhCheck v-if="s.status === 'completed'" /><PhX
                    v-else-if="s.status === 'skipped'"
                  /><span v-else>{{ i + 1 }}</span>
                </button>
              </div>
              <template v-if="selected"
                ><div class="next-stop">
                  <span class="eyebrow">{{
                    selected.status === "pending"
                      ? "YOUR NEXT LITTLE DISCOVERY"
                      : "A LITTLE MEMORY"
                  }}</span>
                  <h2><PhMapPin weight="fill" />{{ selected.name }}</h2>
                  <p>
                    <PhMapPin />{{ selected.address || "手动地点，地址待补充" }}
                  </p>
                  <p>
                    <PhClock />建议停留 {{ selected.duration_minutes }} 分钟
                  </p>
                </div>
                <div class="experience-label">
                  <strong>这一站的小体验</strong
                  ><span
                    >{{ selected.tasks.filter((t) => t.completed).length }} /
                    {{ selected.tasks.length }}</span
                  >
                </div>
                <div class="task-list">
                  <label
                    v-for="t in selected.tasks"
                    :key="t.id"
                    :class="{ checked: t.completed }"
                    ><input
                      type="checkbox"
                      :checked="t.completed"
                      :disabled="store.busy"
                      @change="
                        task(t.id, ($event.target as HTMLInputElement).checked)
                      "
                    /><span>{{ t.description }}</span></label
                  >
                </div>

                <div v-if="selected.status === 'pending'" class="check-actions">
                  <button
                    class="primary"
                    :disabled="store.busy"
                    @click="status(selected, 'completed')"
                  >
                    <PhCheck />手动打卡</button
                  ><button
                    class="outline"
                    :disabled="store.busy"
                    @click="status(selected, 'skipped')"
                  >
                    <PhX />跳过
                  </button>
                </div>
                <button
                  v-else
                  class="primary wide"
                  :disabled="store.busy"
                  @click="status(selected, 'pending')"
                >
                  <PhArrowCounterClockwise />撤销{{
                    selected.status === "completed" ? "打卡" : "跳过"
                  }}
                </button>
                <div class="travel-links">
                  <button class="text-button" @click="copyAddress">
                    <PhCopy />复制地址</button
                  ><button class="text-button" @click="source(selected)">
                    <PhFileText />{{
                      current.conversation_id ? "查看建议" : "查看原文"
                    }}
                  </button>
                </div>
                <p class="tiny-note">
                  手动打卡仅记录你的操作，不使用 GPS 验证到达。
                </p></template
              ></template
            >
          </section>
          <section class="workspace-map">
            <div class="map-title">
              <PhMapTrifold /><span>{{
                page === "confirm"
                  ? "每一个地点，都值得认真确认"
                  : "地图即世界，旅行者即玩家。"
              }}</span
              ><span class="badge">{{transportLabel(current.route?.transport||current.travel_profile?.transport)}}</span>
            </div>
            <div class="navigation-map-stage">
              <MapView
                :trip="current"
                :selected="selected?.id"
                :focus-stop="selectedId"
                :focus-point="routeStepPoint"
                @plan="plan()"
                @select="selectMapStop"
              />
              <section v-if="mapActionStop" class="map-checkin" :aria-label="`${mapActionStop.name}地点卡片`">
                <div class="map-checkin-heading"><div><span>当前地点</span><h3>{{mapActionStop.name}}</h3></div><button class="map-checkin-close" aria-label="关闭地点打卡" @click="mapActionId=''" ><PhX/></button></div>
                <div v-if="mapActionNeighbors.length>1" class="map-checkin-neighbors"><small>此处有多个行程地点</small><button v-for="stop in mapActionNeighbors" :key="stop.id" :aria-pressed="stop.id===mapActionStop.id" @click="selectMapStop(stop.id)">{{stop.name}}</button></div>
                <button v-if="current.status==='draft'||current.status==='planned'" class="map-checkin-button secondary" :disabled="store.busy" @click="edit(mapActionStop)"><PhPencilSimple/>编辑地图地点</button>
                <p class="map-checkin-state">{{mapActionStop.status==='completed'?'已打卡':mapActionStop.status==='skipped'?'已跳过':'等待打卡'}}</p>
                <template v-if="active"><button v-if="mapActionStop.status==='completed'" class="map-checkin-button secondary" :disabled="store.busy" @click="status(mapActionStop,'pending')"><PhArrowCounterClockwise/>撤销打卡</button>
                <template v-else><button class="map-checkin-button" :disabled="store.busy" @click="status(mapActionStop,'completed',true)"><PhCheck/>手动打卡</button><button v-if="mapActionStop.status==='skipped'" class="map-checkin-restore" :disabled="store.busy" @click="status(mapActionStop,'pending')">恢复待完成</button></template></template>
                <template v-else-if="page==='plan'&&current.status==='planned'&&current.route?.provider==='baidu'&&current.route.complete!==false"><p class="map-checkin-state">开始当天旅程后即可打卡。</p><button class="map-checkin-button" :disabled="store.busy" @click="startFromMap"><PhNavigationArrow/>开始当天旅程</button></template>
                <p v-else class="map-checkin-state">请先完成当天路线规划，再开始旅程打卡。</p>
                <p v-if="store.error" class="map-checkin-error" role="alert">{{store.error}}</p>
                <small>手动记录，不验证位置</small>
              </section>
              <button v-if="page==='plan'||page==='explore'" class="sidebar-toggle" :aria-expanded="!mapFullscreen" aria-controls="navigation-sidebar" @click="mapFullscreen=!mapFullscreen">
                <PhSidebarSimple :size="18"/>{{mapFullscreen?'显示侧边栏':'隐藏侧边栏'}}
              </button>
              <button class="journal-toggle" :class="{'with-sidebar-toggle':page==='plan'||page==='explore'}" @click="modal='旅行手账'"><PhBookOpenText :size="18"/>旅行手账</button>
            </div>
            <RouteGuide :trip="current" :stop-id="selected?.id" :busy="store.busy" @refresh="plan()" @focus="point=>routeStepPoint=point"/>
            <div class="map-bottom">
              <PhTree /><span>跟着心情走，把日常走成风景。</span
              ><button class="text-button" @click="source()">
                {{ current.conversation_id ? "查看对话记录" : "查看整篇攻略" }}
                <PhCaretRight />
              </button>
            </div>
          </section>
        </div>
      </template>

      <template v-else-if="page === 'profile'"
        ><section class="profile-cover">
          <img :src="profile.has_cover&&!coverImageFailed?profileImageUrl(profile,'cover'):'/assets/landscape.png'" alt="个人主页背景" @error="coverImageFailed=true" />
          <div class="profile-person">
            <span class="avatar"><img v-if="profile.has_avatar&&!avatarImageFailed" :src="profileImageUrl(profile,'avatar')" alt="用户头像" @error="avatarImageFailed=true"/><span v-else>TR</span></span>
            <div class="profile-info">
              <span class="eyebrow">A TRAVELER AT HEART</span>
              <h1>{{profile.name}}</h1>
              <p>{{profile.bio}}</p>
            </div>
            <div class="profile-actions"><span class="badge">本地游客模式</span><button class="profile-edit" @click="modal='编辑个人资料'"><PhPencilSimple/>编辑资料</button></div>
          </div>
        </section>
        <div class="profile-layout">
          <section class="paper-card">
            <h2>我的旅行纪念</h2>
            <div class="stats">
              <div>
                <strong>{{ store.trips.length }}</strong
                ><span>段旅程</span>
              </div>
              <div>
                <strong>{{
                  store.trips.reduce((n, t) => n + count(t, "completed"), 0)
                }}</strong
                ><span>处已打卡</span>
              </div>
              <div>
                <strong>{{
                  store.trips.filter((t) => t.status === "finished").length
                }}</strong
                ><span>段已完成</span>
              </div>
            </div>
            <div class="postcards">
              <img
                v-for="n in 3"
                :key="n"
                :src="photoUrl(photoHighlights[n])"
                :style="{
                  objectPosition: photoHighlights[n] ? 'center' :
                    n === 1 ? 'left' : n === 2 ? 'center' : 'right',
                }"
                :alt="photoHighlights[n]?.caption || (photoHighlights[n] ? '旅行照片' : '旅行纪念插画')"
                @error="photoFallback"
              />
            </div>
            <p class="soft-text">风景会走远，记忆会留下。</p>
          </section>
          <section class="paper-card menu-list">
            <button @click="go('trips')">
              <PhMapTrifold />历史行程<PhCaretRight /></button
            ><button
              @click="
                showText(
                  '数据与隐私',
                  '此 Demo 是单用户本地应用。个人资料、头像、主页背景、攻略、行程、打卡、手账照片及日志保存在本地数据库中；配置模型后，对话、攻略及生成日志所需的旅行记录和照片会发送至对应模型服务。游客模式无需注册，也没有真实账户功能。',
                )
              "
            >
              <PhShieldCheck />数据与隐私<PhCaretRight /></button
            ><button
              @click="
                showText(
                  '关于 TripQuest',
                  '攻略即任务，地图即世界，旅行者即玩家。\n\n基础 Demo v0.1：支持对话规划、攻略文件导入、手动核对、百度道路规划、任务打卡及本地历史恢复。\n\n地图直接嵌入百度地图，分步指引取决于接口返回；暂不支持语音与实时偏航重算。AI 旅伴支持配置模型，未配置时为对话演示；支持多日旅行，每天最多 8 站。',
                )
              "
            >
              <PhQuestion />关于与使用帮助<PhCaretRight />
            </button><button :disabled="archiveBusy" @click="requestReset"><PhArrowCounterClockwise/>清空全部并重新测试<PhCaretRight/></button>
          </section></div
      ></template>
      <div v-else class="empty">
        <PhMapTrifold :size="48" />
        <h2>先挑一段旅程吧</h2>
        <button class="primary" @click="go('trips')">返回我的旅程</button>
      </div>
    </main>
    <footer class="site-footer" :inert="mapFullscreen">
      <PhFootprints /><span>让攻略，带你走进风景。</span
      ><small>TripQuest · 慢慢出发</small>
    </footer>
    <nav class="mobile-nav" aria-label="移动主导航" :inert="mapFullscreen">
      <button
        :class="{ on: !['import', 'profile'].includes(page) }"
        @click="go('trips')"
      >
        <PhMapTrifold />旅程</button
      ><button :class="{ on: page === 'import' }" @click="go('import')">
        <PhUploadSimple />攻略</button
      ><button :class="{ on: page === 'profile' }" @click="go('profile')">
        <PhUser />我的
      </button>
    </nav>
    <div v-if="store.toast" class="toast" role="status">
      <PhCheckCircle weight="fill" />{{ store.toast }}
    </div>
    <div v-if="modal" class="modal-overlay" @click.self="!archiveBusy && !profileBusy && (modal = '')">
      <section
        ref="modalElement"
        class="modal"
        role="dialog"
        aria-modal="true"
        :aria-label="modal"
        @keydown.esc.stop="!archiveBusy && !profileBusy && (modal = '')"
        @keydown="trapFocus"
        tabindex="-1"
      >
        <div class="modal-heading">
          <h2>
            {{
              modal === "编辑地点"
                ? editing
                  ? "编辑并确认地点"
                  : "添加一处小发现"
                : modal
            }}
          </h2>
          <button :disabled="archiveBusy||profileBusy" @click="modal = ''" aria-label="关闭弹窗"><PhX /></button>
        </div>
        <p v-if="store.error" class="route-problem" role="alert">{{store.error}}</p>
        <template v-if="modal==='删除存档'||modal==='清空全部并重新测试'">
          <p v-if="archiveAction" class="modal-copy">删除《{{archiveAction.title}}》及其关联的 AI 对话上下文。其余行程存档会保留。</p>
          <p v-else class="modal-copy">清除所有旅行存档、上传攻略、AI 对话和出行偏好，并清空浏览器恢复记录。AK 和模型配置会保留，随后进入空白上传／对话页。</p>
          <p class="reset-warning">此操作无法撤销。</p>
          <button class="danger wide" :disabled="archiveBusy" @click="confirmArchiveAction">{{archiveBusy?'正在清理…':archiveAction?'确认删除存档及关联对话':'确认清空并从头开始'}}</button>
          <button class="outline wide" :disabled="archiveBusy" @click="modal=''">取消</button>
        </template>
        <TravelJournal v-else-if="modal==='旅行手账' && current" :key="current.id" :trip-id="current.id" :day-number="dayNumber" @photos-changed="photoChanged" />
        <template v-else-if="modal==='编辑个人资料'">
          <ProfileEditor v-if="profileLoaded" :profile="profile" @saved="profileSaved" @busy="profileBusy=$event" @cancel="modal=''" />
          <template v-else><p v-if="profileLoading" class="soft-text">正在读取个人资料…</p><template v-else><p class="route-problem" role="alert">{{profileError || '个人资料暂时无法读取，请重试。'}}</p><button class="outline wide" @click="refreshProfile">重新加载</button></template></template>
        </template>
        <form v-else-if="modal === '编辑地点'" @submit.prevent="saveStop">
          <label
            >地点名称<input
              v-model="editName"
              required
              maxlength="80"
              placeholder="想去哪里走走？" /></label
          ><label
            >地点地址<input
              v-model="editAddress"
              maxlength="200"
              placeholder="可填写具体地址，辅助百度地图定位"
          /></label>
          <template v-if="browserMapEnabled">
            <button type="button" class="outline wide" :disabled="editSearchBusy||store.busy||!(editName.trim()||editAddress.trim())" @click="searchEditedPlace">
              {{editSearchBusy?'正在搜索…':'从百度地图搜索选点'}}
            </button>
            <p v-if="editSearchError" class="route-problem" role="status">{{editSearchError}}</p>
            <div v-if="editCandidates.length" class="road-segments" aria-label="百度地图候选地点">
              <article v-for="(candidate,i) in editCandidates" :key="i" :class="{chosen:editPlace===candidate}">
                <button type="button" :aria-pressed="editPlace===candidate" @click="editPlace=candidate">
                  <strong>{{candidate.name}}</strong><small>{{candidate.address}}</small>
                </button>
              </article>
            </div>
          </template>
          <div class="form-columns">
            <label
              >停留时间（分钟）<input
                v-model.number="editDuration"
                type="number"
                min="1"
                max="1440"
                required /></label
            ><label
              >建议时段<select v-model="editPeriod">
                <option value="">不限时段</option>
                <option value="morning">上午</option>
                <option value="noon">中午</option>
                <option value="afternoon">下午</option>
                <option value="evening">晚上</option>
              </select></label
            >
          </div>
          <label class="checkbox-line"
            ><input v-model="editLocked" type="checkbox" />锁定此地点顺序</label
          ><button class="primary wide" :disabled="store.busy||editSearchBusy">
            {{editPlace?"保存地图点并重算":"保存并确认地点"}}
          </button>
        </form>
        <form v-else-if="modal === '设置起点'" @submit.prevent="saveOrigin">
          <label
            >从哪里出发<input v-model="originName" required maxlength="80"
          /></label>
          <p class="soft-text">
            修改后会按新起点重新定位并规划当天道路。
          </p>
          <button class="primary wide" :disabled="store.busy">保存起点</button>
        </form>
        <template v-else-if="modal === '确认打卡'"
          ><p>还有小体验没有完成，要先把这一站标记为已打卡吗？</p>
          <p class="soft-text">体验清单会独立保留，之后还可以补上。</p>
          <button
            class="primary wide"
            :disabled="store.busy"
            @click="selected && status(selected, 'completed', true)"
          >
            确认手动打卡</button
          ><button class="outline wide" @click="modal = ''">
            再体验一会儿
          </button></template
        ><template v-else
          ><p class="modal-copy">{{ modalText }}</p>
          <button class="primary wide" @click="modal = ''">
            知道了
          </button></template
        >
      </section>
    </div>
  </div>
</template>

<style scoped>.route-progress{padding:12px;background:#edf1dc;border-radius:10px;font-size:13px;color:#64793d;line-height:1.8}.route-problem{padding:12px;background:#fff1df;border-radius:10px;font-size:12px;color:#9a6b45;line-height:1.8;margin:12px 0}.road-segments{margin:14px 0}.road-segments h3{font-size:15px;color:#6e8242}.road-segments article{display:flex;gap:10px;padding:11px;border:1px solid #dfdfc9;border-radius:10px;margin:8px 0}.road-segments article.chosen{border-color:#6594c0;background:#eef6ff}.road-segments article>button:first-child{display:grid;text-align:left;gap:6px;flex:1;padding:0}.road-segments strong{font-size:13px}.road-segments small,.road-segments p,.road-segments li{font-size:11px;line-height:1.8;color:#9c8d6f}.road-segments ul{padding-left:18px}.road-segments .text-button{font-size:11px;white-space:nowrap}</style>

<style scoped>.stop-title h3 .stop-name{font:inherit;color:inherit;padding:0;text-align:left}.stop-title h3 .stop-name:hover{color:#708b40}.confirm-card.picked{border-color:#9db0c6;background:#f5f8ef}</style>

<style scoped>
.profile-person .avatar{flex-shrink:0;overflow:hidden}.profile-person .avatar img{width:100%;height:100%;object-fit:cover}.profile-info{min-width:0;flex:1}.profile-info h1,.profile-info p{overflow-wrap:anywhere}.profile-info p{white-space:pre-wrap}.profile-actions{margin-left:auto;display:flex;align-items:center;gap:12px;flex-shrink:0}.profile-edit{display:flex;align-items:center;gap:5px;padding:9px 14px;border:1px solid #daddc3;border-radius:18px;color:#71844c;font-size:12px;background:#fffdf5}.profile-edit:hover{background:#eef1df}.profile-edit:focus-visible{outline:2px solid #7e9d75;outline-offset:2px}@media(max-width:760px){.profile-person{flex-wrap:wrap}.profile-actions{margin-left:auto}}@media(max-width:540px){.profile-actions{flex-basis:calc(100% - 63px);margin-left:63px;justify-content:flex-start;gap:8px}.profile-edit{font-size:11px;padding:7px 11px}}
</style>

<style scoped>.trip-entry{position:relative}.trip-entry .trip-card{width:100%;padding-right:76px}.trip-entry .card-chevron{display:none}.delete-archive{position:absolute;right:15px;top:17px;display:flex;align-items:center;gap:4px;color:#a07863;font-size:11px;padding:7px 9px;border:1px solid #e6d9c9;border-radius:16px;background:#fffbf3}.delete-archive:hover{background:#fae9e1;color:#a2523d}.reset-data{display:flex;align-items:center;gap:6px;font-size:12px;color:#9b7961;padding:8px 13px;border:1px solid #ded4bd;border-radius:20px}.reset-data:hover{background:#f5eadb}.reset-warning{font-size:12px;color:#a0634d;margin:18px 0}.danger{background:#a05f4c;color:#fffaf0;border-radius:24px;padding:12px 18px;font-size:14px;margin-bottom:10px}.danger:disabled{opacity:.6}@media(max-width:540px){.trip-entry .trip-card{padding-right:65px}.delete-archive{right:9px;top:12px;font-size:10px;padding:6px 7px}.filter-row{flex-wrap:wrap;gap:10px}.reset-data{font-size:11px}}</style>

<style scoped>
.navigation-map-stage{position:relative;display:flex;flex:1;min-height:480px;min-width:0}
.navigation-map-stage :deep(.map-view){flex:1;min-width:0}
.sidebar-toggle{position:absolute;top:12px;right:14px;z-index:12;min-height:42px;padding:9px 14px;border:1px solid #ded9c3;border-radius:22px;background:#fffdf4;color:#536746;font-size:12px;font-weight:600;box-shadow:0 3px 12px #39452b24}
.sidebar-toggle:hover{background:#eef2df}.sidebar-toggle:focus-visible{outline:3px solid #668d84;outline-offset:2px}
.map-checkin{position:absolute;z-index:11;top:54px;left:12px;width:min(240px,calc(100% - 152px));padding:13px;border:1px solid #dce0c6;border-radius:15px;background:#fffdf5f7;box-shadow:0 4px 18px #39452b25;color:#5a5744}.map-checkin-heading{display:flex;justify-content:space-between;gap:8px}.map-checkin-heading span{font-size:10px;color:#a1967c}.map-checkin-heading h3{font-size:15px;line-height:1.4;overflow-wrap:anywhere;margin:3px 0}.map-checkin-close{align-self:flex-start;padding:3px;color:#9a8e72}.map-checkin-state{font-size:11px;color:#8b9870;margin:3px 0 9px}.map-checkin-button{display:flex;align-items:center;justify-content:center;gap:6px;width:100%;padding:9px 10px;border-radius:16px;background:#718c48;color:#fff;font-size:12px;font-weight:600}.map-checkin-button.secondary{background:#ecefdc;color:#637a40}.map-checkin-button:disabled,.map-checkin-restore:disabled{opacity:.5}.map-checkin-restore{font-size:11px;color:#718450;margin-top:7px}.map-checkin small{display:block;color:#a79a80;font-size:10px;margin-top:7px}.map-checkin-error{color:#a35d43;font-size:11px;margin-top:7px;line-height:1.4}
.map-checkin-neighbors{display:flex;gap:4px;flex-wrap:wrap;margin:5px 0}.map-checkin-neighbors small{width:100%}.map-checkin-neighbors button{padding:4px 8px;border-radius:12px;border:1px solid #dce0c6;color:#637a40;font-size:10px}.map-checkin-neighbors button[aria-pressed=true]{background:#e4ebd2}
.journal-toggle{position:absolute;top:12px;right:14px;z-index:12;display:flex;align-items:center;gap:6px;min-height:42px;padding:9px 14px;border:1px solid #ded9c3;border-radius:22px;background:#fffdf4;color:#536746;font-size:12px;font-weight:600;box-shadow:0 3px 12px #39452b24}.journal-toggle.with-sidebar-toggle{top:62px}.journal-toggle:hover{background:#eef2df}.journal-toggle:focus-visible{outline:3px solid #668d84;outline-offset:2px}.modal-overlay{z-index:110}
.fullscreen-map .workspace-map{position:fixed;inset:0;z-index:90;width:100%;height:100dvh;border:0;background:#e9ede0}
.fullscreen-map .navigation-map-stage{height:100%;min-height:0;flex:1}
.fullscreen-map .navigation-map-stage :deep(.map-view){height:100%;min-height:0;max-height:none}
.fullscreen-map .map-title,.fullscreen-map .map-bottom,.fullscreen-map .route-guide{display:none}
@media(max-width:760px){.navigation-map-stage{min-height:420px}}
@media(max-width:540px){.navigation-map-stage{min-height:260px;max-height:320px}.sidebar-toggle,.journal-toggle{top:max(10px,env(safe-area-inset-top));right:max(10px,env(safe-area-inset-right));min-height:40px;font-size:11px;padding:8px 11px}.journal-toggle.with-sidebar-toggle{top:calc(max(10px,env(safe-area-inset-top)) + 48px)}.fullscreen-map .navigation-map-stage{min-height:0;max-height:none}}
</style>
