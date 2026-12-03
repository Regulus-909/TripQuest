import json
import pytest
from fastapi.testclient import TestClient
from app import main, chat


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'chat.sqlite3')
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': '', 'LLM_BASE_URL': '', 'LLM_MODEL': ''})
    with TestClient(main.app) as client:
        yield client


def test_conversation_to_editable_trip(client):
    conversation = client.post('/api/v1/conversations').json()
    base = '/api/v1/conversations/' + conversation['id']
    assert conversation['mode'] == 'demo'
    assert client.post(base + '/trip').status_code == 409
    result = client.post(base + '/messages', json={'content': '成都一天，想看看老建筑'}).json()
    assert result['plan']['city'] == '成都'
    assert len(result['plan']['stops']) == 3
    result = client.post(base + '/messages', json={'content': '改成两站'}).json()
    assert len(result['plan']['stops']) == 2
    assert len(client.get(base).json()['messages']) == 5
    trip = client.post(base + '/trip').json()
    assert trip['status'] == 'draft'
    assert len(trip['stops']) == 2
    assert all(stop['confirmed'] for stop in trip['stops'])
    assert '改成两站' in trip['content']
    assert client.post(base + '/trip').json()['id'] == trip['id']
    assert client.post('/api/v1/trips/' + trip['id'] + '/plan', json={'mode': 'original'}).status_code == 200


def test_each_new_trip_has_its_own_context_and_can_resume(client, monkeypatch):
    first = client.post('/api/v1/conversations').json()
    first_url = '/api/v1/conversations/' + first['id']
    client.post(first_url + '/messages', json={'content': '成都一天，想少走路'})
    first_trip = client.post(first_url + '/trip').json()

    second = client.post('/api/v1/conversations').json()
    second_url = '/api/v1/conversations/' + second['id']
    captured = []
    original_reply = chat.reply
    async def capture(messages, *args):
        captured.append(messages)
        return await original_reply(messages, *args)
    monkeypatch.setattr(chat, 'reply', capture)
    client.post(second_url + '/messages', json={'content': '杭州一天'})
    second_trip = client.post(second_url + '/trip').json()
    assert first['id'] != second['id']
    assert all('成都' not in message['content'] for message in captured[-1])
    assert second_trip['conversation_id'] == second['id']

    resumed = client.post('/api/v1/trips/' + first_trip['id'] + '/review').json()
    assert resumed['id'] == first['id']
    assert any('成都一天，想少走路' in m['content'] for m in resumed['messages'])
    assert all('杭州一天' not in m['content'] for m in resumed['messages'])
    assert client.post('/api/v1/trips/' + second_trip['id'] + '/review').json()['id'] == second['id']


def test_revised_trip_owns_separate_conversation_and_survives_original_deletion(client):
    first = client.post('/api/v1/conversations').json()
    base = '/api/v1/conversations/' + first['id']
    client.post(base + '/messages', json={'content': '成都一天'})
    original = client.post(base + '/trip').json()
    client.post('/api/v1/trips/' + original['id'] + '/review')
    # Start from the existing trip and keep its previous context in a new archive.
    conversation = main.get_conversation(first['id'])
    conversation['review_ready'] = True
    main.save_conversation(conversation)
    revised = client.post(base + '/trip').json()
    assert revised['id'] != original['id']
    assert revised['conversation_id'] != first['id']
    assert client.post('/api/v1/trips/' + revised['id'] + '/review').json()['id'] == revised['conversation_id']
    assert client.delete('/api/v1/trips/' + original['id']).status_code == 200
    assert client.get('/api/v1/conversations/' + revised['conversation_id']).status_code == 200


def test_unknown_model_profile_text_is_not_a_failed_review():
    profile = chat.TravelProfile.model_validate({'transport': 'driving', 'children': False,
        'child_ages': None, 'pace': '轻松', 'mobility': None, 'start_location': None, 'start_from_first_stop': True})
    assert profile.mobility == '' and profile.child_ages == '' and profile.start_location == ''
    assert profile.children is False and profile.start_from_first_stop is True


def test_follow_up_city_and_plan_invalidation(client):
    base = '/api/v1/conversations/' + client.post('/api/v1/conversations').json()['id']
    result = client.post(base + '/messages', json={'content': '我还没想好'}).json()
    assert result['plan'] is None
    client.post(base + '/messages', json={'content': '成都一天'}).json()
    first = client.post(base + '/trip').json()
    result = client.post(base + '/messages', json={'content': '不去宽窄巷子'}).json()
    assert '宽窄巷子' not in [s['name'] for s in result['plan']['stops']]
    result = client.post(base + '/messages', json={'content': '改成三站'}).json()
    assert len(result['plan']['stops']) == 3
    assert '宽窄巷子' not in [s['name'] for s in result['plan']['stops']]
    second = client.post(base + '/trip').json()
    assert second['id'] != first['id']
    result = client.post(base + '/messages', json={'content': '改成杭州'}).json()
    assert result['plan']['city'] == '杭州'
    result = client.post(base + '/messages', json={'content': '改成三天'}).json()
    assert len(result['plan']['days']) == 3
    assert len(client.post(base + '/trip').json()['days']) == 3


def test_chat_failure_keeps_original_context(client, monkeypatch):
    base = '/api/v1/conversations/' + client.post('/api/v1/conversations').json()['id']
    client.post(base + '/messages', json={'content': '上海一天'})
    before = client.get(base).json()
    async def fail(*args, **kwargs):
        raise RuntimeError('secret-provider-error')
    monkeypatch.setattr(chat, 'reply', fail)
    result = client.post(base + '/messages', json={'content': '改成两站'})
    assert result.status_code == 502
    assert 'secret-provider-error' not in result.text
    assert client.get(base).json() == before
    assert client.post(base + '/messages', json={'content': '   '}).status_code == 422


@pytest.mark.anyio
async def test_live_adapter_uses_server_configuration(monkeypatch):
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': 'test-only', 'LLM_BASE_URL': 'https://model.invalid/v1', 'LLM_MODEL': 'test-model'})
    captured = {}
    class Response:
        def raise_for_status(self):
            pass
        def json(self):
            return {'choices': [{'message': {'content': json.dumps({'reply': '我先了解一下，你想在成都玩多久？', 'plan': None})}}]}
    class FakeClient:
        def __init__(self, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def post(self, endpoint, **kwargs):
            captured.update(endpoint=endpoint, **kwargs)
            return Response()
    monkeypatch.setattr(chat.httpx, 'AsyncClient', FakeClient)
    result, mode = await chat.reply([{'role': 'user', 'content': '想去成都'}])
    assert mode == 'live'
    assert result.reply
    assert captured['endpoint'] == 'https://model.invalid/v1/chat/completions'
    assert captured['json']['messages'][0]['role'] == 'system'
    assert captured['json']['messages'][1]['content'] == '想去成都'


@pytest.fixture
def anyio_backend():
    return 'asyncio'

@pytest.mark.anyio
async def test_bad_model_json_is_retried_once_without_losing_user_request(monkeypatch):
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': 'test-only', 'LLM_BASE_URL': 'https://model.invalid/v1', 'LLM_MODEL': 'test-model'})
    requests = []
    class FakeClient:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, endpoint, **kwargs):
            requests.append(kwargs['json']['messages'].copy())
            content = '{broken' if len(requests) == 1 else json.dumps({'reply': '请补充是否带小孩。', 'plan': None})
            class Response:
                def raise_for_status(self): pass
                def json(self): return {'choices': [{'message': {'content': content}}]}
            return Response()
    monkeypatch.setattr(chat.httpx, 'AsyncClient', FakeClient)
    reply, mode = await chat.reply([{'role': 'user', 'content': '主要自驾'}])
    assert mode == 'live' and '小孩' in reply.reply and len(requests) == 2
    assert {'role': 'user', 'content': '主要自驾'} in requests[1]
