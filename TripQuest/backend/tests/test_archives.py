import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import main, chat


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'archives.sqlite3')
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': '', 'LLM_BASE_URL': '', 'LLM_MODEL': ''})
    with TestClient(main.app) as client:
        yield client


def upload(client):
    return client.post('/api/v1/documents', files={'file': ('攻略.md', '第一天：人民公园'.encode())}).json()['document_id']


def test_delete_archive_clears_related_context_but_preserves_other_trips(client):
    doc = upload(client)
    conversation = client.post(f'/api/v1/documents/{doc}/conversation').json()
    trip = main.sample_trip()
    trip.update(document_id=doc, conversation_id=conversation['id'])
    main.save(trip)
    review = client.post(f'/api/v1/trips/{trip["id"]}/review').json()
    other = client.post('/api/v1/demo').json()
    response = client.delete(f'/api/v1/trips/{trip["id"]}')
    assert response.status_code == 200
    assert set(response.json()['conversation_ids']) == {conversation['id'], review['id']}
    assert client.get(f'/api/v1/trips/{trip["id"]}').status_code == 404
    assert client.get(f'/api/v1/trips/{other["id"]}').json() == other
    for cid in (conversation['id'], review['id']):
        assert client.get(f'/api/v1/conversations/{cid}').status_code == 404
        assert client.post(f'/api/v1/conversations/{cid}/messages', json={'content': '继续'}).status_code == 404
    assert client.post(f'/api/v1/documents/{doc}/conversation').status_code == 404
    assert client.delete(f'/api/v1/trips/{trip["id"]}').status_code == 404


def test_delete_shared_context_detaches_surviving_snapshot_without_removing_its_guide(client):
    doc = upload(client)
    conversation = client.post(f'/api/v1/documents/{doc}/conversation').json()
    first = main.sample_trip(); first.update(document_id=doc, conversation_id=conversation['id']);main.save(first)
    second = main.sample_trip();second.update(document_id=doc, conversation_id=conversation['id'], review_conversation_id=conversation['id'], source_trip_id=first['id']);main.save(second)
    response = client.delete(f'/api/v1/trips/{first["id"]}')
    assert response.status_code == 200 and response.json()['deleted']['documents'] == 0
    remaining = client.get(f'/api/v1/trips/{second["id"]}').json()
    assert remaining['stops'] == second['stops'] and remaining['document_id'] == doc
    assert 'conversation_id' not in remaining and 'review_conversation_id' not in remaining
    assert 'source_trip_id' not in remaining
    assert main.document_source(doc)['content']
    fresh = client.post(f'/api/v1/trips/{second["id"]}/review')
    assert fresh.status_code == 200 and fresh.json()['id'] != conversation['id']


def test_reset_removes_all_data_and_restarts_without_resurrecting_seed_or_context(client):
    doc = upload(client)
    convo = client.post(f'/api/v1/documents/{doc}/conversation').json()
    extra = client.post('/api/v1/conversations').json()
    before = client.get('/api/v1/trips').json()
    result = client.delete('/api/v1/local-data')
    assert result.status_code == 200 and result.json()['all']
    assert result.json()['deleted'] == {'trips': len(before), 'conversations': 2, 'documents': 1}
    assert client.get('/api/v1/trips').json() == []
    for cid in (convo['id'], extra['id']):
        assert client.get(f'/api/v1/conversations/{cid}').status_code == 404
    with TestClient(main.app) as restarted:
        assert restarted.get('/api/v1/trips').json() == []
        assert restarted.post(f'/api/v1/documents/{doc}/conversation').status_code == 404
        fresh = restarted.post('/api/v1/conversations').json()
        assert fresh['id'] not in (convo['id'], extra['id'])
        assert len(fresh['messages']) == 1 and fresh['plan'] is None
        assert not fresh.get('profile') and not fresh.get('source_document_id')


def test_deleting_last_trip_does_not_create_another_sample_on_restart(client):
    for trip in client.get('/api/v1/trips').json():
        assert client.delete('/api/v1/trips/'+trip['id']).status_code == 200
    with TestClient(main.app) as restarted:
        assert restarted.get('/api/v1/trips').json() == []


def test_late_model_reply_cannot_restore_reset_conversation(client, monkeypatch):
    conversation = client.post('/api/v1/conversations').json()
    async def delayed(*args):
        main.reset_local_data()
        return chat.ModelReply(reply='这是清空前开始的旧回答'), 'demo'
    monkeypatch.setattr(chat, 'reply', delayed)
    response = client.post(f'/api/v1/conversations/{conversation["id"]}/messages', json={'content': '成都一天'})
    assert response.status_code == 409
    assert client.get(f'/api/v1/conversations/{conversation["id"]}').status_code == 404
    with main.connection() as con:
        assert con.execute('SELECT COUNT(*) FROM conversations').fetchone()[0] == 0


def test_late_initial_document_analysis_and_trip_update_cannot_restore_deleted_data(client, monkeypatch):
    doc = upload(client)
    monkeypatch.setattr(chat, 'mode', lambda: 'live')
    async def delayed(*args):
        main.reset_local_data()
        return chat.ModelReply(reply='旧攻略的迟到分析'), 'live'
    monkeypatch.setattr(chat, 'reply', delayed)
    assert client.post(f'/api/v1/documents/{doc}/conversation').status_code == 409
    trip = client.post('/api/v1/demo').json()
    client.delete(f'/api/v1/trips/{trip["id"]}')
    with pytest.raises(HTTPException) as error:
        main.save(trip, require_existing=True)
    assert error.value.status_code == 409
    assert client.get('/api/v1/trips').json() == []


@pytest.mark.anyio
async def test_upload_finishing_after_reset_is_rejected(client):
    class PendingUpload:
        filename = 'guide.md'
        async def read(self, size):
            main.reset_local_data()
            return b'# guide\n1. Park'
    with pytest.raises(HTTPException) as error:
        await main.document(PendingUpload())
    assert error.value.status_code == 409
    with main.connection() as con:
        assert con.execute('SELECT COUNT(*) FROM documents').fetchone()[0] == 0
