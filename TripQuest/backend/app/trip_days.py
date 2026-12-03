"""Day-level state while keeping legacy single-day trips compatible."""
from fastapi import HTTPException


def get_day(trip, number=1):
    if not trip.get('days'):
        if number != 1:
            raise HTTPException(404, '这一天不存在')
        return trip
    day = next((d for d in trip['days'] if d['day_number'] == number), None)
    if day is None:
        raise HTTPException(404, '这一天不存在')
    return day


def stops_on_day(trip, number=1):
    get_day(trip, number)
    return [s for s in trip['stops'] if s.get('day_number', 1) == number]


def sync_status(trip):
    if not trip.get('days'):
        return
    statuses = [d['status'] for d in trip['days']]
    if all(s == 'finished' for s in statuses):
        trip['status'] = 'finished'
    elif any(s in ['active', 'finished'] for s in statuses):
        trip['status'] = 'active'
    elif all(s == 'planned' for s in statuses):
        trip['status'] = 'planned'
    else:
        trip['status'] = 'draft'


def require_editable(trip, number=1):
    if get_day(trip, number)['status'] in ['active', 'finished']:
        raise HTTPException(409, '当天旅行开始后不能修改地点或路线，其他未开始的天仍可编辑')


def invalidate_day(trip, number=1):
    day = get_day(trip, number)
    day.update(status='draft', route=None)
    trip['route'] = None
    sync_status(trip)
