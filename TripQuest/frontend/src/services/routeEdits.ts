import type { Place, Trip } from '../store';

const position = (place?: Place | null) =>
  place ? [place.uid, place.lng, place.lat] : null;

function routeInputs(trip: Trip) {
  return JSON.stringify([
    trip.origin.name, position(trip.origin.place),
    [...trip.stops].sort((a,b) => a.original_order - b.original_order)
      .map(s => [s.id, s.name, s.address, s.confirmed, position(s.place)]),
  ]);
}

// This is called only after a successful user edit, never on loading a
// trip, panning the map, or updating the store with a calculated route.
export function shouldRecalculateAfterEdit(before: Trip, after: Trip): boolean {
  return before.id === after.id
    && after.status !== 'active' && after.status !== 'finished'
    && after.stops.length > 0 && after.stops.every(s => s.confirmed)
    && routeInputs(before) !== routeInputs(after);
}
