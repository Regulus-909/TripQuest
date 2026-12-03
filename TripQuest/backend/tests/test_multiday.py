from copy import deepcopy
import json
import pytest
from fastapi.testclient import TestClient
from app import main, chat, guide_planner


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'days.sqlite3')
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': '', 'LLM_BASE_URL': '', 'LLM_MODEL': ''})
    with TestClient(main.app) as client:
        yield client


def upload(client, text):
    response = client.post('/api/v1/documents', files={'file': ('多日攻略.md', text.encode())})
    assert response.status_code == 200
    return response.json()['document_id']


def install_model(monkeypatch, payload, captured=None):
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': 'test-key', 'LLM_BASE_URL': 'https://model.invalid/v1', 'LLM_MODEL': 'test-model'})
    class FakeClient:
        def __init__(self, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def post(self, endpoint, **kwargs):
            if captured is not None:
                captured.update(endpoint=endpoint, **kwargs)
            if isinstance(payload, Exception):
                raise payload
            class Response:
                def raise_for_status(self):
                    pass
                def json(self):
                    return {'choices': [{'message': {'content': payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)}}]}
            return Response()
    monkeypatch.setattr(guide_planner.httpx, 'AsyncClient', FakeClient)


def test_location_only_confirmation_preserves_model_timing(client, monkeypatch):
    text, plan = proposal()
    original = plan['days'][0]['stops'][0]
    original.update(duration_minutes=135, period='afternoon', order_locked=True)
    install_model(monkeypatch, plan)
    trip = client.post('/api/v1/trips', json={'document_id': upload(client, text)}).json()
    stop = trip['stops'][0]
    base = '/api/v1/trips/' + trip['id']
    updated = client.patch(base + '/stops/' + stop['id'], json={'name': stop['name'], 'confirmed': True}).json()
    saved = updated['stops'][0]
    assert saved['confirmed']
    assert (saved['duration_minutes'], saved['period'], saved['order_locked']) == (135, 'afternoon', True)
    assert client.get(base).json()['stops'][0] == saved


def test_added_place_gets_model_timing_without_user_fields(client, monkeypatch):
    trip = client.post('/api/v1/demo').json()
    captured = {}
    install_model(monkeypatch, {'duration_minutes': 95, 'period': 'morning', 'order_locked': False}, captured)
    result = client.post('/api/v1/trips/' + trip['id'] + '/stops', json={'name': '成都博物馆', 'confirmed': True})
    assert result.status_code == 200
    stop = result.json()['stops'][-1]
    assert (stop['duration_minutes'], stop['period'], stop['timing_source']) == (95, 'morning', 'llm')
    context = json.loads(captured['json']['messages'][1]['content'])
    assert context['name'] == '成都博物馆' and len(context['existing_stops']) == len(trip['stops'])


def test_added_place_model_failure_preserves_trip(client, monkeypatch):
    trip = client.post('/api/v1/demo').json()
    base = '/api/v1/trips/' + trip['id']
    install_model(monkeypatch, RuntimeError('private-provider-error'))
    response = client.post(base + '/stops', json={'name': '成都博物馆', 'confirmed': True})
    assert response.status_code == 502 and 'private-provider-error' not in response.text
    assert client.get(base).json() == trip


def proposal():
    lines = [f'{i + 1}. 景点{i + 1}：拍照' for i in range(10)]
    days = []
    for number, indexes in enumerate([range(4), range(4, 7), range(7, 10)], 1):
        days.append({'day_number': number, 'title': f'片区{number}', 'city': '成都', 'summary': '按片区分组，停留时长为建议。', 'stops': [
            {'name': f'景点{i + 1}', 'duration_minutes': 40, 'tasks': ['拍照'], 'source_excerpt': lines[i], 'period': None, 'order_locked': False}
            for i in indexes]})
    return '# 成都三日攻略\n城市：成都\n' + '\n'.join(lines), {'title': '成都三日慢游', 'city': '成都', 'days': days, 'warnings': []}


def test_whole_document_llm_plan_preserves_all_stops(client, monkeypatch):
    text, result = proposal()
    doc_id = upload(client, text)
    captured = {}
    install_model(monkeypatch, result, captured)
    response = client.post('/api/v1/trips', json={'document_id': doc_id, 'requested_days': 3})
    assert response.status_code == 200
    trip = response.json()
    assert trip['planner_mode'] == 'llm'
    assert [len([s for s in trip['stops'] if s['day_number'] == day]) for day in [1, 2, 3]] == [4, 3, 3]
    assert len({s['id'] for s in trip['stops']}) == 10
    assert all(not s['confirmed'] for s in trip['stops'])
    assert trip['content'] == text
    request = json.loads(captured['json']['messages'][1]['content'])
    assert request['guide_text'] == text and request['requested_days'] == 3
    assert client.get('/api/v1/trips/' + trip['id']).json()['days'] == trip['days']


@pytest.mark.parametrize('kind', ['hallucinated_place', 'invented_excerpt', 'invalid_days', 'too_many_in_day', 'bad_json', 'upstream_failure'])
def test_bad_model_never_saves_partial_trip_and_can_retry(client, monkeypatch, kind):
    text, result = proposal()
    doc_id = upload(client, text)
    before = len(client.get('/api/v1/trips').json())
    invalid = deepcopy(result)
    if kind == 'hallucinated_place':
        invalid['days'][0]['stops'][0]['name'] = '原文不存在的景点'
    elif kind == 'invented_excerpt':
        invalid['days'][0]['stops'][0]['source_excerpt'] = '这是一段虚构引用'
    elif kind == 'invalid_days':
        invalid['days'][1]['day_number'] = 1
    elif kind == 'too_many_in_day':
        invalid['days'][0]['stops'] *= 3
    elif kind == 'bad_json':
        invalid = 'not JSON'
    else:
        invalid = RuntimeError('private-provider-error')
    install_model(monkeypatch, invalid)
    response = client.post('/api/v1/trips', json={'document_id': doc_id})
    assert response.status_code == 502
    assert 'private-provider-error' not in response.text
    assert len(client.get('/api/v1/trips').json()) == before
    install_model(monkeypatch, result)
    assert client.post('/api/v1/trips', json={'document_id': doc_id}).status_code == 200


def test_offline_explicit_days_and_large_list_not_rejected(client):
    text = '# 杭州慢游\n城市：杭州\n## 第一天 湖边\n1. 西湖：散步\n## Day 2 园林\n1. 曲院风荷：休息'
    trip = client.post('/api/v1/trips', json={'document_id': upload(client, text)}).json()
    assert len(trip['days']) == 2
    assert [s['day_number'] for s in trip['stops']] == [1, 2]
    assert trip['planner_mode'] == 'offline'
    text, _ = proposal()
    trip = client.post('/api/v1/trips', json={'document_id': upload(client, text)}).json()
    assert len(trip['stops']) == 10 and len(trip['days']) == 2
    assert '不是 LLM' in trip['parse_notice']


def test_multiday_docx_import(client):
    from io import BytesIO
    from zipfile import ZipFile
    ns = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    lines = ['# 成都两日游', '城市：成都', '## 第一天', '1. 人民公园：喝茶', '## 第二天', '1. 文殊院：慢慢逛']
    output = BytesIO()
    with ZipFile(output, 'w') as archive:
        body = ''.join('<w:p><w:r><w:t>' + line + '</w:t></w:r></w:p>' for line in lines)
        archive.writestr('word/document.xml', f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
    doc = client.post('/api/v1/documents', files={'file': ('两日攻略.docx', output.getvalue())}).json()
    trip = client.post('/api/v1/trips', json={'document_id': doc['document_id']}).json()
    assert len(trip['days']) == 2
    assert [(s['day_number'], s['name']) for s in trip['stops']] == [(1, '人民公园'), (2, '文殊院')]


def test_daily_routes_tasks_and_undo_are_isolated(client):
    text = '# 两日游\n## 第一天\n1. 河畔步道：散步\n## 第二天\n1. 街角书店：读书'
    trip = client.post('/api/v1/trips', json={'document_id': upload(client, text)}).json()
    base = '/api/v1/trips/' + trip['id']
    first, second = trip['stops']
    client.patch(base + '/stops/' + second['id'], json={'name': second['name'], 'confirmed': True})
    response = client.post(base + '/plan', json={'mode': 'original', 'day_number': 2})
    assert response.status_code == 200  # Day one is deliberately unconfirmed.
    assert response.json()['days'][0]['route'] is None
    second_route = response.json()['days'][1]['route']
    client.post(base + '/start', json={'day_number': 2})
    assert client.patch(base + '/tasks/' + first['tasks'][0]['id'], json={'completed': True}).status_code == 409
    assert client.patch(base + '/tasks/' + second['tasks'][0]['id'], json={'completed': True}).status_code == 200
    client.patch(base + '/stops/' + second['id'] + '/status', json={'status': 'completed'})
    assert client.patch(base + '/stops/' + first['id'], json={'name': first['name'], 'confirmed': True}).status_code == 200
    client.put(base + '/origin', json={'day_number': 1, 'name': '第一天酒店'})
    changed = client.get(base).json()
    assert changed['days'][1]['route'] == second_route
    assert changed['days'][1]['status'] == 'finished'
    assert changed['days'][1]['origin']['name'] == '待设置起点'
    client.post(base + '/plan', json={'day_number': 1, 'mode': 'optimized'})
    client.post(base + '/start', json={'day_number': 1})
    finished = client.patch(base + '/stops/' + first['id'] + '/status', json={'status': 'skipped'}).json()
    assert finished['status'] == 'finished'
    restored = client.patch(base + '/stops/' + second['id'] + '/status', json={'status': 'pending'}).json()
    assert restored['status'] == 'active'
    assert restored['days'][0]['status'] == 'finished'
    assert restored['days'][1]['status'] == 'active'
    assert client.get(base).json()['stops'][1]['tasks'][0]['completed']
