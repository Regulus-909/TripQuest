from copy import deepcopy
import pytest
from fastapi.testclient import TestClient
from app import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'map.sqlite3')
    monkeypatch.setattr(main.chat, 'settings', lambda: {'LLM_API_KEY': '', 'LLM_BASE_URL': '', 'LLM_MODEL': ''})
    with TestClient(main.app) as client:
        yield client


def place(uid, offset=0):
    return {'provider': 'baidu', 'uid': uid, 'name': '测试地点', 'address': '测试地址', 'city': '成都',
            'lat': 30.65 + offset, 'lng': 104.06 + offset, 'coord_type': 'BD09LL'}


def prepare(client):
    trip = client.post('/api/v1/demo').json()
    base = '/api/v1/trips/' + trip['id']
    origin = place('origin')
    client.put(base + '/origin', json={'name': '测试起点', 'place': origin})
    legs, previous = [], origin
    for index, stop in enumerate(trip['stops']):
        target = place('poi-' + str(index), (index + 1) / 1000)
        response = client.patch(base + '/stops/' + stop['id'], json={'name': stop['name'], 'confirmed': True, 'place': target})
        assert response.status_code == 200
        legs.append({'from_uid': previous['uid'], 'to_uid': target['uid'], 'stop_id': stop['id'], 'distance_m': 100,
            'duration_s': 80, 'polyline': [{'lat': previous['lat'], 'lng': previous['lng']}, {'lat': target['lat'], 'lng': target['lng']}]})
        previous = target
    return base, trip, legs


def test_browser_route_stores_real_points_and_geometry(client):
    base, trip, legs = prepare(client)
    result = client.post(base + '/plan/browser', json={'legs': legs})
    assert result.status_code == 200
    result = result.json()
    assert result['status'] == 'planned'
    assert result['route']['provider'] == 'baidu'
    assert result['route']['distance_m'] == 400
    assert result['route']['duration_s'] == 320
    assert result['route']['legs'] == legs
    assert client.get(base).json()['origin']['place']['uid'] == 'origin'
    assert client.get(base).json()['stops'][0]['place']['coord_type'] == 'BD09LL'


def test_legacy_demo_endpoint_cannot_overwrite_real_map_route(client):
    base, trip, legs = prepare(client)
    before = client.post(base + '/plan/browser', json={'legs': legs}).json()['route']
    response = client.post(base + '/plan', json={'mode': 'original'})
    assert response.status_code == 409
    assert client.get(base).json()['route'] == before


def test_driving_routes_cannot_be_saved_as_walking(client):
    base, trip, legs = prepare(client)
    saved = main.load(trip['id'])
    saved['travel_profile'] = {'transport': 'driving', 'children': True}
    main.save(saved)
    assert client.post(base + '/plan/browser', json={'legs': legs, 'transport': 'walking'}).status_code == 409
    response = client.post(base + '/plan/browser', json={'legs': legs, 'transport': 'driving'})
    assert response.status_code == 200 and response.json()['route']['transport'] == 'driving'


def test_invalid_or_stale_route_does_not_overwrite_previous_plan(client):
    base, trip, legs = prepare(client)
    before = client.post(base + '/plan/browser', json={'legs': legs}).json()['route']
    assert client.post(base + '/plan/browser', json={'legs': legs[::-1]}).status_code == 409
    stale = deepcopy(legs)
    stale[0]['from_uid'] = 'another-origin'
    assert client.post(base + '/plan/browser', json={'legs': stale}).status_code == 409
    empty = deepcopy(legs)
    empty[0]['polyline'] = []
    assert client.post(base + '/plan/browser', json={'legs': empty}).status_code == 422
    single = deepcopy(legs)
    single[0]['polyline'] = single[0]['polyline'][:1]
    assert client.post(base + '/plan/browser', json={'legs': single}).status_code == 422
    duplicate = deepcopy(legs)
    duplicate[0]['polyline'] = [duplicate[0]['polyline'][0]] * 2
    assert client.post(base + '/plan/browser', json={'legs': duplicate}).status_code == 422
    assert client.get(base).json()['route'] == before


def test_route_setup_records_explicit_mode_without_inventing_family_details(client):
    base, trip, legs = prepare(client)
    client.post(base + '/plan/browser', json={'legs': legs})
    response = client.put(base + '/route-transport', json={'transport': 'driving'})
    assert response.status_code == 200
    changed = response.json()
    assert changed['travel_profile'] == {'transport': 'driving'}
    assert changed['route'] is None
    client.post(base + '/plan/browser', json={'transport': 'driving', 'legs': legs})
    client.post(base + '/start')
    assert client.put(base + '/route-transport', json={'transport': 'walking'}).status_code == 409


def test_route_requires_confirmed_real_locations(client):
    base, trip, legs = prepare(client)
    changed = client.patch(base + '/stops/' + trip['stops'][0]['id'], json={'name': '新地点', 'confirmed': True}).json()
    assert changed['stops'][0]['place'] is None
    assert client.post(base + '/plan/browser', json={'legs': legs}).status_code == 409
    invalid = place('invalid')
    invalid['lat'] = 100
    assert client.put(base + '/origin', json={'name': '不合法坐标', 'place': invalid}).status_code == 422


def test_partial_roads_are_saved_as_partial_and_never_cross_an_unknown_stop(client):
    base, trip, legs = prepare(client)
    saved = main.load(trip['id']);saved['stops'][1]['place'] = None;main.save(saved)
    response = client.post(base+'/plan/browser', json={'legs':[legs[0],legs[3]],'partial':True})
    assert response.status_code == 200
    result = response.json()
    assert result['route']['provider'] == 'baidu' and result['route']['complete'] is False
    assert result['status'] == 'draft' and len(result['route']['gaps']) == 2
    assert client.post(base+'/start').status_code == 409
    fake = deepcopy(legs[2]);fake['from_uid'] = legs[0]['to_uid']
    assert client.post(base+'/plan/browser', json={'legs':[fake],'partial':True}).status_code == 409


def test_mixed_route_stores_actual_mode_on_each_leg(client):
    base, trip, legs = prepare(client)
    saved=main.load(trip['id']);saved['travel_profile']={'transport':'mixed'};main.save(saved)
    for i,leg in enumerate(legs):
        leg['transport']='walking' if i%2 else 'driving'
        leg['intent']='road_transfer' if leg['transport']=='driving' else 'walking'
    response=client.post(base+'/plan/browser',json={'transport':'mixed','legs':legs})
    assert response.status_code==200
    route=response.json()['route']
    assert route['complete'] and route['transport']=='mixed'
    assert route['legs'][0]['transport']=='driving' and route['legs'][1]['transport']=='walking'


def test_suggested_mixed_route_does_not_invent_a_user_preference(client):
    base, trip, legs = prepare(client)
    query = client.post(base+'/navigation/queries',json={'stop_id':trip['stops'][0]['id'],'route_transport':'mixed'})
    assert query.status_code == 200
    for leg in legs:
        leg['transport']='walking'
    response=client.post(base+'/plan/browser',json={'transport':'mixed','legs':legs})
    assert response.status_code==200
    result=response.json()
    assert result['route']['suggested_transport'] is True
    assert not (result.get('travel_profile') or {}).get('transport')


def test_route_step_instructions_survive_reload_and_invalid_coordinates_do_not_overwrite(client):
    base, trip, legs = prepare(client)
    legs[0]['steps'] = [{'description': '沿测试步道前行', 'distance_m': 100,
        'position': legs[0]['polyline'][0]}]
    response = client.post(base + '/plan/browser', json={'legs': legs})
    assert response.status_code == 200
    before = client.get(base).json()['route']
    assert before['legs'][0]['steps'] == legs[0]['steps']
    broken = deepcopy(legs)
    broken[0]['steps'][0]['position']['lat'] = 100
    assert client.post(base + '/plan/browser', json={'legs': broken}).status_code == 422
    assert client.get(base).json()['route'] == before


def test_real_route_travel_checkin_persists_and_can_be_undone(client):
    base, trip, legs = prepare(client)
    planned = client.post(base + '/plan/browser', json={'legs': legs})
    assert planned.status_code == 200 and planned.json()['route']['provider'] == 'baidu'
    started = client.post(base + '/start', json={'day_number': 1})
    assert started.status_code == 200 and started.json()['status'] == 'active'
    stop = trip['stops'][0]
    path = base + '/stops/' + stop['id'] + '/status'
    checked = client.patch(path, json={'status': 'completed'})
    assert checked.status_code == 200
    saved = client.get(base).json()
    assert saved['stops'][0]['status'] == 'completed' and saved['stops'][0]['checked_at']
    assert saved['route']['provider'] == 'baidu' and saved['stops'][1]['status'] == 'pending'
    assert client.patch(path, json={'status': 'pending'}).status_code == 200
    saved = client.get(base).json()
    assert saved['stops'][0]['status'] == 'pending' and saved['stops'][0]['checked_at'] is None
    assert saved['route']['provider'] == 'baidu'


def test_partial_route_preserves_specific_failure_reasons_and_rejects_wrong_gap(client):
    base, trip, legs = prepare(client)
    missing=trip['stops'][1]['id']
    payload={'legs':[legs[0], legs[2], legs[3]], 'partial':True,
             'gaps':[{'stop_id':missing,'reason':'中山陵入口候选不明确，请补充想去的区域'}]}
    response=client.post(base+'/plan/browser',json=payload)
    assert response.status_code==200
    assert response.json()['route']['gaps']==payload['gaps']
    assert client.get(base).json()['route']['gaps']==payload['gaps']
    before=response.json()['route']
    payload['gaps']=[{'stop_id':trip['stops'][0]['id'],'reason':'这个路段其实已经成功'}]
    assert client.post(base+'/plan/browser',json=payload).status_code==409
    assert client.get(base).json()['route']==before


def test_map_coordinate_edit_rejects_old_route_even_if_poi_uid_stays_the_same(client):
    base, trip, original = prepare(client)
    before = client.get(base).json()
    assert client.post(base + '/plan/browser', json={
        'legs': original, 'expected_updated_at': before['updated_at'],
    }).status_code == 200
    old_version = client.get(base).json()['updated_at']
    stop = trip['stops'][0]
    moved = place(original[0]['to_uid'], .02)
    edit = client.patch(base + '/stops/' + stop['id'], json={
        'name': stop['name'], 'confirmed': True, 'place': moved, 'navigation_manual': True,
    })
    assert edit.status_code == 200
    edited = edit.json()
    assert edited['route'] is None and edited['status'] == 'draft'
    assert edited['stops'][0]['navigation_manual']
    assert client.post(base + '/plan/browser', json={
        'legs': original, 'expected_updated_at': old_version,
    }).status_code == 409
    assert client.get(base).json()['route'] is None

    new_legs = deepcopy(original)
    point = {'lng': moved['lng'], 'lat': moved['lat']}
    new_legs[0]['polyline'][-1] = new_legs[1]['polyline'][0] = point
    new_route = client.post(base + '/plan/browser', json={
        'legs': new_legs, 'expected_updated_at': edited['updated_at'],
    })
    assert new_route.status_code == 200
    assert new_route.json()['route']['legs'][0]['polyline'][-1] == point


def test_time_only_edit_preserves_road_but_new_address_invalidates_old_point(client):
    base, trip, legs = prepare(client)
    old_route = client.post(base + '/plan/browser', json={'legs': legs}).json()['route']
    stop = trip['stops'][0]
    url = base + '/stops/' + stop['id']
    time_edit = client.patch(url, json={'name': stop['name'], 'duration_minutes': 46}).json()
    assert time_edit['status'] == 'planned'
    assert time_edit['route'] == old_route
    assert time_edit['stops'][0]['duration_minutes'] == 46

    address_edit = client.patch(url, json={'name': stop['name'], 'address': '新的测试地址'}).json()
    assert address_edit['route'] is None
    changed_stop = next(s for s in address_edit['stops'] if s['id'] == stop['id'])
    assert changed_stop['place'] is None
    assert changed_stop['address'] == '新的测试地址'


def test_edit_origin_and_remove_stop_replans_current_adjacencies(client):
    base, trip, legs = prepare(client)
    assert client.post(base + '/plan/browser', json={'legs': legs}).status_code == 200
    origin = place('new-origin', .015)
    response = client.put(base + '/origin', json={'name': '新的出发地', 'place': origin})
    assert response.status_code == 200 and response.json()['route'] is None
    assert client.delete(base + '/stops/' + trip['stops'][0]['id']).status_code == 200
    edited = client.get(base).json()
    assert [s['id'] for s in edited['stops']] == [s['id'] for s in trip['stops'][1:]]
    assert client.post(base + '/plan/browser', json={'legs': legs}).status_code == 409
    changed = deepcopy(legs[1:])
    changed[0]['from_uid'] = origin['uid']
    changed[0]['polyline'][0] = {'lng': origin['lng'], 'lat': origin['lat']}
    route = client.post(base + '/plan/browser', json={
        'legs': changed, 'expected_updated_at': edited['updated_at'],
    })
    assert route.status_code == 200
    assert route.json()['route']['legs'] == changed
