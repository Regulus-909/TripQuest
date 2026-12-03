import type {Stop} from '../store';

// Only use the actual map projection and already resolved stop coordinates.
export function stopNearMapClick(map:any,sdk:any,stops:Stop[],pixel:{x:number;y:number}|undefined,radius=28):string|undefined{
 if(!pixel||!Number.isFinite(pixel.x)||!Number.isFinite(pixel.y))return;
 let nearest:string|undefined,limit=radius*radius;
 for(const stop of stops){
  const place=stop.place;if(!place)continue;
  try{
   const point=map.pointToPixel(new sdk.Point(place.lng,place.lat));
   if(!point||!Number.isFinite(point.x)||!Number.isFinite(point.y))continue;
   const distance=(point.x-pixel.x)**2+(point.y-pixel.y)**2;
   if(distance<=limit){nearest=stop.id;limit=distance;}
  }catch{/* A map projection that is not ready must not select an arbitrary place. */}
 }
 return nearest;
}
