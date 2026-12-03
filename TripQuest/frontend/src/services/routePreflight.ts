import type {Trip} from '../store';
export function originText(trip:Trip){
 const name=(trip.origin?.name||'').trim();
 return trip.travel_profile?.start_location?.trim()||(!['待设置起点','河岸旅店'].includes(name)?name:'');
}
export function missingOrigin(trip:Trip){
 return !trip.origin?.place&&!trip.travel_profile?.start_from_first_stop&&!originText(trip);
}
