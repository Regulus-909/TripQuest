import type {RouteInfo,Stop} from '../store';

export function roadPaths(route:RouteInfo|null|undefined){
 if(route?.provider!=='baidu')return [];
 return (route.legs||[]).filter(leg=>leg.polyline.length>=2&&leg.polyline.every(p=>
  Number.isFinite(p.lng)&&Number.isFinite(p.lat)&&Math.abs(p.lng)<=180&&Math.abs(p.lat)<=90));
}

// A saved leg ends at stop_id and starts at the previous stop in route order.
// The first leg starts at the trip origin, which has no check-in status.
export function visibleRoadPaths(route:RouteInfo|null|undefined,stops:Stop[]){
 const ordered=[...stops].sort((a,b)=>a.original_order-b.original_order);
 const indices=new Map(ordered.map((stop,index)=>[stop.id,index]));
 return roadPaths(route).filter(leg=>{
  const index=indices.get(leg.stop_id);
  if(index===undefined||index===0)return true;
  const from=ordered[index-1],to=ordered[index];
  if(!from.place||!to.place||from.place.uid!==leg.from_uid||to.place.uid!==leg.to_uid)return true;
  return from.status!=='completed'||to.status!=='completed';
 });
}

// Keep road geometry separate from marker coordinates: never substitute straight lines.
export function drawRoadRoutes(sdk:any,map:any,route:RouteInfo|null|undefined,selected?:string,stops?:Stop[]){
 const viewport:any[]=[];
 const visible=stops?new Set(visibleRoadPaths(route,stops)):null;
 for(const leg of roadPaths(route)){
  const path=leg.polyline.map(p=>new sdk.Point(p.lng,p.lat));
  if(!visible||visible.has(leg)){
   map.addOverlay(new sdk.Polyline(path,{strokeColor:'#ffffff',strokeWeight:11,strokeOpacity:.95}));
   map.addOverlay(new sdk.Polyline(path,{strokeColor:leg.stop_id===selected?'#2674d8':'#3f8739',strokeWeight:7,strokeOpacity:1}));
  }
  for(const point of path)viewport.push(point);
 }
 return viewport;
}

// Two corners cover the whole route without asking the SDK to scan every vertex again.
export function viewportBounds(points:{lng:number;lat:number}[]){
 if(!points.length)return [];
 let west=Infinity,east=-Infinity,south=Infinity,north=-Infinity;
 for(const p of points){west=Math.min(west,p.lng);east=Math.max(east,p.lng);south=Math.min(south,p.lat);north=Math.max(north,p.lat);}
 return west===east&&south===north?[{lng:west,lat:south}]:[{lng:west,lat:south},{lng:east,lat:north}];
}
