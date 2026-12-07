import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from 'typescript';
function moduleUrl(file){
 const fileUrl=new URL(file,import.meta.url);
 const source=readFileSync(fileUrl,'utf8').replace("import {ref} from 'vue';","const ref=value=>({value});").replace("import.meta.env.VITE_BAIDU_BROWSER_AK","'test-only'");
 const output=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ['"](\.[^'"]+)['"]/g,(_,name)=>'from '+JSON.stringify(moduleUrl(new URL(name+'.ts',fileUrl))));
 return 'data:text/javascript;base64,'+Buffer.from(output).toString('base64');
}
const baidu=await import(moduleUrl('../src/services/baidu.ts'));
const geometry=await import(moduleUrl('../src/services/routeGeometry.ts'));
const mapClicks=await import(moduleUrl('../src/services/mapClicks.ts'));
const place=(uid,lng=104,lat=30)=>({uid,name:uid,address:'测试',city:'成都',lng,lat,provider:'baidu',coord_type:'BD09LL'});
const from=place('hotel'),to=place('park-gate',104.01,30.01);
function sdkFor(mode,broken=false){
 const calls=[];
 class Point{constructor(lng,lat){Object.assign(this,{lng,lat});}}
 class Service{
  constructor(city,options){this.options=options;}
  getStatus(){return 0;}
  search(start,end){calls.push({mode,start,end});queueMicrotask(()=>this.options.onSearchComplete({getNumPlans:()=>1,getPlan:()=>({getNumRoutes:()=>1,getRoute:()=>({getPath:()=>{if(broken)throw Error('bad-sdk-data');return [start,new Point(104.003,30.009),end];}}),getDistance:()=>1200,getDuration:()=>600})}));}
 }
 globalThis.window={BMapGL:{Map:class{},Point,[mode]:Service},setTimeout,clearTimeout};
 return calls;
}
function trip(mode){return {travel_profile:{transport:mode},origin:{place:from},city:'成都',stops:[{id:'stop',confirmed:true,place:to,original_order:0}]};}

test('walking/driving/cycling each get road geometry from their corresponding SDK service',async()=>{
 for(const [mode,service] of [['walking','WalkingRoute'],['driving','DrivingRoute'],['cycling','RidingRoute']]){
  const calls=sdkFor(service),progress=[];
  const route=await baidu.walkingPlan(trip(mode),text=>progress.push(text));
  assert.equal(calls.length,1);assert.equal(route.transport,mode);
  assert.equal(route.legs[0].polyline.length,3);assert.equal(route.distance_m,1200);
  assert.ok(progress[0].includes('1/1'));
  const overlays=[];const sdk={Point:window.BMapGL.Point,Polyline:class{constructor(path,style){Object.assign(this,{path,style});}}};
  const viewport=geometry.drawRoadRoutes(sdk,{addOverlay:p=>overlays.push(p)},route,'stop');
  assert.equal(overlays.length,2);assert.equal(viewport.length,3);
  assert.equal(overlays[1].style.strokeColor,'#2674d8');
  assert.deepEqual(overlays[1].path[1],new sdk.Point(104.003,30.009));
 }
});
test('SDK extraction exceptions reject instead of leaving the route hanging',async()=>{
 sdkFor('WalkingRoute',true);
 await assert.rejects(baidu.walkingPlan(trip('walking')),/数据无法读取/);
});
test('unsupported transport never silently changes to walking',async()=>{
 await assert.rejects(baidu.walkingPlan(trip('transit')),/还不能/);
});
test('markers or demo routes never become fabricated road lines',()=>{
 assert.deepEqual(geometry.roadPaths(null),[]);
 assert.deepEqual(geometry.roadPaths({provider:'demo',legs:[]}),[]);
 assert.deepEqual(geometry.roadPaths({provider:'baidu',legs:[{polyline:[{lng:104,lat:30}]}]}),[]);
});

test('only hide a road segment when both of its trip stops are checked in',()=>{
 const stops=['a','b','c','d'].map((id,index)=>({id,original_order:index,status:index<2?'completed':index===2?'skipped':'pending',place:place(id,104+index*.01,30)}));
 const line=[{lng:104,lat:30},{lng:104.01,lat:30.01}];
 const legs=[['hotel','a','a'],['a','b','b'],['b','c','c'],['c','d','d']].map(([from_uid,to_uid,stop_id])=>({from_uid,to_uid,stop_id,polyline:line}));
 const route={provider:'baidu',legs};
 assert.deepEqual(geometry.visibleRoadPaths(route,stops).map(l=>l.stop_id),['a','c','d']);
 const overlays=[];const sdk={Point:class{constructor(lng,lat){Object.assign(this,{lng,lat});}},Polyline:class{constructor(path,style){Object.assign(this,{path,style});}}};
 const viewport=geometry.drawRoadRoutes(sdk,{addOverlay:p=>overlays.push(p)},route,'b',stops);
 assert.equal(overlays.length,6);
 assert.equal(viewport.length,8); // Hidden segments still contribute to the full-trip viewport.
 stops[1].status='pending';
 assert.equal(geometry.visibleRoadPaths(route,stops).length,4);
 stops[1].status='completed';stops[2].status='completed';
 assert.deepEqual(geometry.visibleRoadPaths(route,stops).map(l=>l.stop_id),['a','d']);
 legs[1].from_uid='unrelated-place';
 assert.ok(geometry.visibleRoadPaths(route,stops).some(l=>l.stop_id==='b'));
});

test('co-located stops use the previous itinerary stop, not another stop with the same map id',()=>{
 const stops=['a','b','c'].map((id,i)=>({id,original_order:i,status:i?'completed':'pending',place:place('shared')}));
 const line=[{lng:104,lat:30},{lng:104.01,lat:30.01}];
 const route={provider:'baidu',legs:[{stop_id:'b',from_uid:'shared',to_uid:'shared',polyline:line},{stop_id:'c',from_uid:'shared',to_uid:'shared',polyline:line}]};
 assert.deepEqual(geometry.visibleRoadPaths(route,stops).map(l=>l.stop_id),['b']);
});

test('map click fallback selects only a nearby resolved stop using map pixels',()=>{
 const sdk={Point:class{constructor(lng,lat){Object.assign(this,{lng,lat});}}};
 const map={pointToPixel:point=>({x:point.lng,y:point.lat})};
 const stops=[{id:'first',place:{lng:100,lat:100}},{id:'second',place:{lng:130,lat:100}},{id:'unlocated'}];
 assert.equal(mapClicks.stopNearMapClick(map,sdk,stops,{x:126,y:100}),'second');
 assert.equal(mapClicks.stopNearMapClick(map,sdk,stops,{x:100,y:124}),'first');
 assert.equal(mapClicks.stopNearMapClick(map,sdk,stops,{x:200,y:200}),undefined);
 assert.equal(mapClicks.stopNearMapClick(map,sdk,stops,undefined),undefined);
 assert.equal(mapClicks.stopNearMapClick({pointToPixel(){throw Error('not ready');}},sdk,stops,{x:100,y:100}),undefined);
});

const resolver=await import(moduleUrl('../src/services/navigationResolver.ts'));
test('already confirmed locations and manual edits are reused without any extra selection',async()=>{
 const input={...trip('walking'),updated_at:'v1'};
 input.stops[0].navigation_mode='';
 const unused=async()=>{throw Error('must not request confirmation or look up again');};
 const result=await resolver.resolveDayNavigation(input,1,{queries:unused,search:unused,recommend:unused,commit:unused},()=>{});
 assert.deepEqual(result.issues,[]);assert.equal(result.trip,null);
 input.stops[0].navigation_mode='driving';input.stops[0].navigation_manual=true;
 assert.deepEqual((await resolver.resolveDayNavigation(input,1,{queries:unused,search:unused,recommend:unused,commit:unused},()=>{})).issues,[]);
});
test('missing endpoints are automatically resolved and committed once, preserving source confirmations',async()=>{
 const input={...trip('driving'),updated_at:'v1'};input.stops[0].place=null;
 let commits=0;
 const result=await resolver.resolveDayNavigation(input,1,{
  queries:async()=>({queries:['公园停车场'],city:'成都'}),search:async()=>[to],
  recommend:async()=>({place:to,reason:'实际停车场候选'}),commit:async body=>{
   commits++;assert.equal(body.stops[0].stop_id,'stop');assert.equal(body.stops[0].place,to);
   assert.equal(body.transport,'driving');assert.equal(input.stops[0].confirmed,true);return input;
  }
 },()=>{});
 assert.equal(commits,1);assert.deepEqual(result.issues,[]);
});
test('ambiguous destinations are collected together rather than forcing a loop of dialogs',async()=>{
 const input={...trip('walking'),updated_at:'v1'};input.stops=[{...input.stops[0],place:null,name:'地点甲'},{...input.stops[0],id:'other',place:null,name:'地点乙'}];
 const result=await resolver.resolveDayNavigation(input,1,{
  queries:async()=>({queries:['入口'],city:'成都'}),search:async()=>[],recommend:async()=>({place:null,reason:'无法可靠匹配'}),
  commit:async()=>{throw Error('must not invent a location');}
 },()=>{});
 assert.equal(result.issues.length,2);assert.equal(result.trip,null);assert.ok(input.stops.every(s=>s.confirmed));
});

test('mixed travel selects separate road services per leg and labels road transfer as a recommendation',async()=>{
 sdkFor('WalkingRoute');window.BMapGL.DrivingRoute=window.BMapGL.WalkingRoute;
 const input=trip('mixed');input.stops=[{...input.stops[0],id:'near',place:place('near',104.005,30.005)},
  {...input.stops[0],id:'far',original_order:1,place:place('far',104.2,30.2)}];
 const route=await baidu.walkingPlan(input);
 assert.equal(route.legs[0].transport,'walking');assert.equal(route.legs[1].transport,'driving');
 assert.equal(route.legs[1].intent,'road_transfer');assert.equal(route.complete,true);
 assert.ok(route.legs.every(leg=>leg.polyline.length>=2));
});
test('an unlocated destination does not hide other valid road legs or invent a connection across the gap',async()=>{
 sdkFor('WalkingRoute');
 const input=trip('walking');input.stops=['a','b','c','d'].map((id,i)=>({...input.stops[0],id,original_order:i,place:i===1?null:place(id,104+.01*(i+1),30+.01*(i+1))}));
 const route=await baidu.walkingPlan(input,undefined,{allowPartial:true});
 assert.deepEqual(route.legs.map(l=>l.stop_id),['a','d']);assert.deepEqual(route.gaps.map(g=>g.stop_id),['b','c']);
 assert.equal(route.complete,false);assert.equal(route.legs[1].from_uid,'c');
});

test('SDK connection failure stops before per-leg retries instead of repeating a timeout for every segment',async()=>{
 let scripts=0;
 globalThis.window={setTimeout,clearTimeout};
 globalThis.document={getElementById:()=>null,createElement:()=>({remove(){}}),head:{appendChild:script=>{scripts++;queueMicrotask(()=>script.onerror());}}};
 await assert.rejects(baidu.walkingPlan(trip('walking'),undefined,{allowPartial:true}),/SDK/);
 assert.equal(scripts,1);
 delete globalThis.document;
});

test('walking and cycling keep actual step text, distances and map positions, without inventing driving instructions',()=>{
 const plan={getNumRoutes:()=>1,getRoute:()=>({getNumSteps:()=>3,getStep:i=>i===2?{getDescription:()=>{throw Error('missing description');}}:{getDescription:html=>{assert.equal(html,false);return i?'右转进入步道':'沿<b>测试路</b>向前';},getDistance:()=>i?80:120,getPosition:()=>({lng:104+i*.001,lat:30})}})};
 for(const mode of ['walking','cycling']){
  const steps=baidu.readRouteSteps(plan,mode);
  assert.deepEqual(steps.map(s=>s.description),['沿测试路向前','右转进入步道']);
  assert.equal(steps[0].distance_m,120);assert.deepEqual(steps[1].position,{lng:104.001,lat:30});
 }
 assert.deepEqual(baidu.readRouteSteps(plan,'driving'),[]);
});

test('invalid step metadata is omitted without losing a valid road route',()=>{
 const plan={getNumRoutes:()=>1,getRoute:()=>({getNumSteps:()=>2,getStep:i=>({getDescription:()=>i?'继续前行':'',getDistance:()=>30,getPosition:()=>({lng:NaN,lat:30})})})};
 assert.deepEqual(baidu.readRouteSteps(plan,'walking'),[{description:'继续前行',distance_m:30,position:null}]);
});

const tasks=await import(moduleUrl('../src/services/routeTask.ts'));
test('changing days cancels a hanging task immediately and consumes its late rejection',async()=>{
 const controller=new AbortController();let lateReject;
 const pending=tasks.abortable(new Promise((_,reject)=>lateReject=reject),controller.signal);
 controller.abort();await assert.rejects(pending,{name:'AbortError'});
 lateReject(new Error('stale SDK timeout'));
 await Promise.resolve();
});
test('changing days during POI search never recommends or commits stale navigation points',async()=>{
 const controller=new AbortController();let searchStarted;
 const started=new Promise(resolve=>searchStarted=resolve),input=trip('walking');input.stops[0].place=null;
 const pending=resolver.resolveDayNavigation(input,1,{
  queries:async()=>({queries:['入口'],city:'成都'}),search:async()=>{searchStarted();return new Promise(()=>{});},
  recommend:async()=>{throw Error('stale recommendation');},commit:async()=>{throw Error('stale commit');}
 },()=>{},controller.signal);
 await started;controller.abort();await assert.rejects(pending,{name:'AbortError'});
});
test('a failed ambiguous search asks LLM to refine region and keywords once, then uses real returned candidates',async()=>{
 const input=trip('walking');input.stops[0].place=null;let attempts=0,committed=0;
 const result=await resolver.resolveDayNavigation(input,1,{
  queries:async body=>{attempts++;if(attempts===2){assert.deepEqual(body.failed_queries,['古城附近']);assert.deepEqual(body.candidates,[]);}return {queries:[attempts===1?'古城附近':'成都 黄龙溪古镇南门'],city:'成都'};},
  search:async word=>word.includes('黄龙溪')?[to]:[],recommend:async body=>({place:body.candidates[0]||null,reason:'AI 根据原文选定实际入口候选'}),
  commit:async body=>{committed++;assert.equal(body.stops[0].place,to);return input;}
 },()=>{});
 assert.equal(attempts,2);assert.equal(committed,1);assert.deepEqual(result.issues,[]);
});
test('unresolvable region surfaces one useful clarification without sending an invented search to maps',async()=>{
 const input=trip('walking');input.stops[0].place=null;
 const result=await resolver.resolveDayNavigation(input,1,{
  queries:async()=>({queries:[],city:'待填写',reason:'原文没有城市信息。',question:'你说的古城在哪座城市？'}),
  search:async()=>{throw Error('must not search');},recommend:async()=>{throw Error('must not select');},commit:async()=>{throw Error('must not save');}
 },()=>{});
 assert.equal(result.trip,null);assert.match(result.issues[0].reason,/哪座城市/);
});
test('large road viewports use only bounding corners while preserving all road geometry',()=>{
 const points=Array.from({length:200000},(_,i)=>({lng:100+i/100000,lat:25+(i%50)/1000}));
 assert.deepEqual(geometry.viewportBounds(points),[{lng:100,lat:25},{lng:101.99999,lat:25.049}]);
 assert.equal(points.length,200000);
});

const archive=await import(moduleUrl('../src/services/archiveState.ts'));
function fakeStorage(entries){
 const data=new Map(entries);
 return {get length(){return data.size;},key:i=>[...data.keys()][i]??null,getItem:key=>data.get(key)??null,removeItem:key=>data.delete(key)};
}
test('full reset clears all app recovery keys while preserving unrelated browser data',()=>{
 const storage=fakeStorage([['tripquest-conversation-id','old-chat'],['tripquest-document-id','old-doc'],['tripquest-legacy-test','old'],['unrelated-login','keep']]);
 archive.clearRecoveryStorage(storage,{all:true,conversation_ids:[]});
 assert.equal(storage.length,1);assert.equal(storage.getItem('unrelated-login'),'keep');
});
test('deleting one archive only clears recovery pointers for its related context',()=>{
 const storage=fakeStorage([['tripquest-conversation-id','deleted-chat'],['tripquest-document-id','unrelated-doc'],['unrelated-login','keep']]);
 archive.clearRecoveryStorage(storage,{all:false,trip_id:'deleted-trip',conversation_ids:['deleted-chat'],document_ids:['deleted-doc']});
 assert.equal(storage.getItem('tripquest-conversation-id'),null);
 assert.equal(storage.getItem('tripquest-document-id'),'unrelated-doc');
});

const agentBridge=await import(moduleUrl('../src/services/mapAgent.ts'));
function poiSdk(){
 const calls=[];
 class Point{constructor(lng,lat){Object.assign(this,{lng,lat});}}
 class LocalSearch{
  constructor(city,options){Object.assign(this,{city,options});}
  getStatus(){return 0;}
  clearResults(){}
  done(){queueMicrotask(()=>this.options.onSearchComplete({getCurrentNumPois:()=>1,getPoi:()=>({uid:'gate',title:'公园南门',address:'成都',city:'成都',point:new Point(104.01,30.01)})}));}
  search(keyword,options){calls.push({kind:'city',keyword,options});this.done();}
  searchNearby(keyword,center,radius){calls.push({kind:'nearby',keyword,center,radius});this.done();}
 }
 globalThis.window={BMapGL:{Map:class{},Point,LocalSearch},setTimeout,clearTimeout};
 return calls;
}
test('map tools execute Baidu city/nearby searches and verification always makes a fresh provider call',async()=>{
 const calls=poiSdk();
 const city={id:'s',name:'search_map_places',keyword:'公园南门',city:'成都'};
 await baidu.executeMapTool(city);await baidu.executeMapTool(city);
 const result=await baidu.executeMapTool({id:'v',name:'verify_map_candidate',keyword:'公园南门',city:'成都',center:to,radius_m:150});
 assert.equal(calls.length,3);assert.equal(calls[0].options.forceLocal,true);
 assert.equal(calls[2].kind,'nearby');assert.equal(calls[2].radius,150);assert.equal(calls[2].center.lng,to.lng);
 assert.equal(result.places[0].uid,'gate');
});
test('the agent bridge returns actual map evidence to each LLM tool call before accepting a destination',async()=>{
 const calls=poiSdk(),progress=[];let stage=0;
 const final=await agentBridge.runMapAgent({stop_id:'target'},async(path,body)=>{
  stage++;
  if(stage===1){assert.equal(path,'/agent');return {run_id:'run',status:'tool',call:{id:'search',name:'search_map_places',keyword:'公园',city:'成都'}};}
  assert.equal(path,'/agent/run/result');assert.equal(body.places[0].uid,'gate');
  if(stage===2){assert.equal(body.call_id,'search');return {run_id:'run',status:'tool',call:{id:'verify',name:'verify_map_candidate',keyword:'公园南门',city:'成都',center:to,radius_m:150}};}
  assert.equal(body.call_id,'verify');return {run_id:'run',status:'done',place:to,reason:'已回查',verification_run_id:'run'};
 },baidu.executeMapTool,text=>progress.push(text));
 assert.equal(final.verification_run_id,'run');assert.equal(calls.length,2);assert.ok(progress[1].includes('回查'));
});
test('cancelling tool execution never posts its late map result back to the model',async()=>{
 let started,requests=0;const ready=new Promise(resolve=>started=resolve),controller=new AbortController();
 const pending=agentBridge.runMapAgent({},async()=>{requests++;return {status:'tool',run_id:'run',call:{id:'s',name:'search_map_places',keyword:'城墙',city:'成都'}};},async()=>{started();return new Promise(()=>{});},()=>{},controller.signal);
 await ready;controller.abort();await assert.rejects(pending,{name:'AbortError'});assert.equal(requests,1);
});
test('one unclear stop does not stop subsequent map-tool resolutions and verified IDs accompany the commit',async()=>{
 const input={...trip('walking'),updated_at:'v1',stops:[{id:'wall',name:'古城墙下',confirmed:true,place:null,original_order:0},{id:'park',name:'公园',confirmed:true,place:null,original_order:1}]};
 let invoked=0,commits=0;
 const result=await resolver.resolveDayNavigation(input,1,{
  agent:async body=>{invoked++;return body.stop_id==='wall'?{place:null,reason:'仍不能确认是哪段城墙'}:{place:to,reason:'地图回查通过',verification_run_id:'verified'};},
  commit:async body=>{commits++;assert.equal(body.stops.length,1);assert.equal(body.stops[0].verification_run_id,'verified');return input;}
 },()=>{});
 assert.equal(invoked,2);assert.equal(commits,1);assert.equal(result.issues[0].stop_id,'wall');
});

test('a finished agent response with a coordinate but no verification record is never adopted',async()=>{
 await assert.rejects(agentBridge.runMapAgent({},async()=>({status:'done',run_id:'run',place:to,reason:'没有核查证明'}),async()=>({places:[]}),()=>{}),/缺少地图核查记录/);
});

const preflight=await import(moduleUrl('../src/services/routePreflight.ts'));
test('routing preflight asks for actual origin only when no usable start is already known',()=>{
 const input={origin:{name:'待设置起点'},travel_profile:{transport:'mixed'}};
 assert.equal(preflight.missingOrigin(input),true);
 assert.equal(preflight.missingOrigin({...input,travel_profile:{start_from_first_stop:true}}),false);
 assert.equal(preflight.missingOrigin({...input,origin:{name:'南京南站'}}),false);
 assert.equal(preflight.missingOrigin({...input,origin:{name:'待设置起点',place:from}}),false);
 assert.equal(preflight.missingOrigin({...input,travel_profile:{start_location:'南京南站'}}),false);
});
test('resolver geocodes a user-entered origin name instead of asking for it again',async()=>{
 const input={...trip('walking'),updated_at:'v1',origin:{name:'南京南站'},stops:[{...trip('walking').stops[0],name:'公园',navigation_manual:true}]};
 let originBody;
 const result=await resolver.resolveDayNavigation(input,1,{
  agent:async body=>{originBody=body;return {place:from,reason:'已定位'};},
  commit:async body=>{assert.equal(body.origin,from);return input;}
 },()=>{});
 assert.equal(originBody.origin_name,'南京南站');assert.deepEqual(result.issues,[]);
});

const routeEdits=await import(moduleUrl('../src/services/routeEdits.ts'));
test('only saved route-input changes trigger automatic recalculation',()=>{
 const snapshot={id:'trip',status:'planned',origin:{name:'酒店',place:from},stops:[
  {id:'a',name:'东门',address:'东路',confirmed:true,place:to,original_order:0,duration_minutes:40},
  {id:'b',name:'公园',address:'西路',confirmed:true,place:place('park'),original_order:1},
 ]};
 const changed=(mutate)=>{const next=structuredClone(snapshot);mutate(next);return routeEdits.shouldRecalculateAfterEdit(snapshot,next);};
 assert.equal(changed(t=>{t.stops[0].duration_minutes=50;}),false);
 assert.equal(changed(t=>{t.origin.place.lng+=.01;}),true);
 assert.equal(changed(t=>{t.stops[0].place.lat+=.01;}),true);
 assert.equal(changed(t=>{t.stops[0].address='新地址';}),true);
 assert.equal(changed(t=>{t.stops.splice(0,1);}),true);
 assert.equal(changed(t=>{t.stops.push({...t.stops[0],id:'c',original_order:3});}),true);
 assert.equal(changed(t=>{[t.stops[0].original_order,t.stops[1].original_order]=[1,0];}),true);
 assert.equal(changed(t=>{t.stops[0].name='新点';t.stops[0].confirmed=false;}),false);
 assert.equal(changed(t=>{t.origin.place.lng+=.01;t.status='active';}),false);
});

test('road recalculation uses the current stop coordinates through Baidu driving JS service',async()=>{
 const calls=sdkFor('DrivingRoute');
 const before={...trip('driving'),id:'trip',status:'planned'};
 const oldRoute=await baidu.walkingPlan(before);
 const after=structuredClone(before);
 after.stops[0].place.lng+=.025; // An edited point can keep its original UID.
 assert.equal(routeEdits.shouldRecalculateAfterEdit(before,after),true);
 const updated=await baidu.walkingPlan(after);
 assert.equal(calls.length,2);
 assert.equal(calls[1].mode,'DrivingRoute');
 assert.notEqual(calls[0].end.lng,calls[1].end.lng);
 assert.equal(updated.legs[0].polyline.at(-1).lng,after.stops[0].place.lng);
 assert.equal(updated.legs[0].to_uid,oldRoute.legs[0].to_uid);
});

test('recalculating after a map edit keeps other confirmed POIs as-is',async()=>{
 const trip={id:'keep',updated_at:'v1',origin:{name:'酒店',place:from},
  travel_profile:{transport:'driving'},stops:[
   {id:'known',name:'城墙附近',confirmed:true,place:to,navigation_mode:'walking',original_order:0},
   {id:'new',name:'后续新地点',confirmed:true,place:null,original_order:1},
  ]};
 const calls=[];
 const resolution=await resolver.resolveDayNavigation(trip,1,{
  agent:async body=>{calls.push(body.stop_id);return {place:place('new'),reason:'verified'};},
  commit:async body=>{assert.deepEqual(body.stops.map(s=>s.stop_id),['new']);return trip;},
 },()=>{},undefined,{keepLocated:true});
 assert.deepEqual(calls,['new']);
 assert.deepEqual(resolution.issues,[]);
});
