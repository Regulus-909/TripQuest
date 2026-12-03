import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from app import main, chat, journal


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'journal.sqlite3')
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': '', 'LLM_BASE_URL': '', 'LLM_MODEL': ''})
    with TestClient(main.app) as client:
        yield client


def make_active_trip():
    trip = main.sample_trip()
    trip['status'] = 'active'
    trip['days'] = [{'day_number': 1, 'title': '第一天', 'status': 'active'},
                    {'day_number': 2, 'title': '第二天', 'status': 'active'}]
    for index, stop in enumerate(trip['stops']):
        stop['day_number'] = 1 if index < 2 else 2
        stop['status'] = 'completed' if index in (0, 2) else 'pending'
    main.save(trip)
    return trip


def test_photos_and_automatic_generation_are_scoped_to_the_whole_trip(client, monkeypatch):
    trip = make_active_trip()
    other = client.post('/api/v1/demo').json()
    base = '/api/v1/trips/' + trip['id']
    png = b'\x89PNG\r\n\x1a\nexample'
    uploaded = client.post(base + '/journal/photos', files={'file': ('photo.png', png, 'image/png')},
                           data={'caption': '湖边', 'day_number': '2'})
    assert uploaded.status_code == 200
    photo_id = uploaded.json()['id']
    assert client.get(base + '/journal/photos/' + photo_id).content == png
    assert client.get('/api/v1/trips/' + other['id'] + '/journal/photos/' + photo_id).status_code == 404
    assert client.get(base + '/journal').json()['status'] == 'waiting'
    calls = []
    async def fake_generate(saved_trip, photos):
        calls.append((saved_trip, photos))
        return '这是两天的旅行日志。', True
    monkeypatch.setattr(journal, 'generate', fake_generate)
    client.patch(base + '/stops/' + trip['stops'][1]['id'] + '/status', json={'status': 'skipped'})
    assert not calls
    client.patch(base + '/stops/' + trip['stops'][3]['id'] + '/status', json={'status': 'completed'})
    result = client.get(base + '/journal').json()
    assert result['status'] == 'ready' and result['content'] == '这是两天的旅行日志。'
    assert result['used_photos'] and calls[0][1][0]['caption'] == '湖边'
    assert calls[0][0]['stops'][1]['status'] == 'skipped'
    assert client.get('/api/v1/trips/' + other['id'] + '/journal').json()['photos'] == []
    assert client.delete(base).status_code == 200
    assert client.get(base + '/journal/photos/' + photo_id).status_code == 404


def test_journal_reports_unconfigured_model_and_allows_retry(client, monkeypatch):
    trip = make_active_trip()
    trip['status'] = 'finished'
    main.save(trip)
    base = '/api/v1/trips/' + trip['id'] + '/journal'
    assert client.post(base + '/generate').status_code == 200
    result = client.get(base).json()
    assert result['status'] == 'failed' and '配置' in result['error']
    async def fake_generate(*args): return '补写的日志', False
    monkeypatch.setattr(journal, 'generate', fake_generate)
    assert client.post(base + '/generate').status_code == 200
    assert client.get(base).json()['content'] == '补写的日志'


def test_reopening_trip_invalidates_inflight_generation(client, monkeypatch):
    trip = make_active_trip()
    for day in trip['days']:
        day['status'] = 'finished'
    for stop in trip['stops']:
        stop['status'] = 'completed'
    trip['status'] = 'finished'
    main.save(trip)
    base = '/api/v1/trips/' + trip['id']
    async def delayed(*args):
        main.set_status(trip['id'], trip['stops'][0]['id'], main.Status(status='pending'), BackgroundTasks())
        return '过期日志', False
    monkeypatch.setattr(journal, 'generate', delayed)
    assert client.post(base + '/journal/generate').status_code == 200
    state = client.get(base + '/journal').json()
    assert state['status'] == 'waiting' and state['content'] == '' and not state['trip_finished']


def test_upload_validation_and_reset(client):
    trip = make_active_trip()
    base = '/api/v1/trips/' + trip['id'] + '/journal'
    assert client.post(base + '/generate').status_code == 409
    assert client.post(base + '/photos', files={'file': ('bad.png', b'not-an-image', 'image/png')}).status_code == 422
    assert client.post(base + '/photos', files={'file': ('big.jpg', b'\xff\xd8\xff' + b'x' * (4 * 1024 * 1024), 'image/jpeg')}).status_code == 413
    client.post(base + '/photos', files={'file': ('ok.jpg', b'\xff\xd8\xffabc', 'image/jpeg')})
    assert client.delete('/api/v1/local-data').status_code == 200
    with main.connection() as con:
        assert con.execute('SELECT count(*) FROM journal_photos').fetchone()[0] == 0


def test_highlights_choose_at_most_four_unique_photos_across_trips(client):
    trip = make_active_trip()
    other = client.post('/api/v1/demo').json()
    url = '/api/v1/journal/photo-highlights'
    assert client.get(url).json() == []

    def upload(trip_id, content):
        response = client.post('/api/v1/trips/' + trip_id + '/journal/photos',
            files={'file': ('photo.jpg', b'\xff\xd8\xff' + content, 'image/jpeg')})
        assert response.status_code == 200
        return response.json()['id']

    first = upload(trip['id'], b'one')
    assert [photo['id'] for photo in client.get(url).json()] == [first]
    upload(other['id'], b'one')  # Same file in a different journey is still one photo.
    assert len(client.get(url).json()) == 1
    for number in range(2, 6):
        upload(trip['id'] if number % 2 else other['id'], str(number).encode())
        assert len(client.get(url).json()) == min(number, 4)
    chosen = client.get(url).json()
    assert len({p['id'] for p in chosen}) == 4
    contents = [client.get('/api/v1/trips/' + p['trip_id'] + '/journal/photos/' + p['id']).content for p in chosen]
    assert len(set(contents)) == 4
    assert client.delete('/api/v1/trips/' + other['id']).status_code == 200
    assert all(p['trip_id'] == trip['id'] for p in client.get(url).json())
    assert client.delete('/api/v1/local-data').status_code == 200
    assert client.get(url).json() == []


@pytest.mark.anyio
async def test_text_only_model_fallback_is_reported(monkeypatch):
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': 'test', 'LLM_BASE_URL': 'https://model.invalid/v1', 'LLM_MODEL': 'model'})
    requests = []
    class Response:
        def __init__(self, status): self.status_code = status
        def raise_for_status(self): assert self.status_code == 200
        def json(self): return {'choices': [{'message': {'content': '旅行日志'}}]}
    class FakeClient:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, endpoint, **kwargs):
            requests.append(kwargs['json'])
            return Response(400 if len(requests) == 1 else 200)
    monkeypatch.setattr(journal.httpx, 'AsyncClient', FakeClient)
    trip = main.sample_trip()
    text, used_photos = await journal.generate(trip, [{'mime':'image/png','data':b'photo','caption':'湖边'}])
    assert text == '旅行日志' and used_photos is False
    assert requests[0]['messages'][0]['content'][1]['type'] == 'image_url'
    assert isinstance(requests[1]['messages'][0]['content'], str)
    assert '湖边' in requests[1]['messages'][0]['content']


@pytest.fixture
def anyio_backend():
    return 'asyncio'
