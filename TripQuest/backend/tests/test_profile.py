import pytest
from fastapi.testclient import TestClient
from app import main, chat


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'profile.sqlite3')
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': '', 'LLM_BASE_URL': '', 'LLM_MODEL': ''})
    with TestClient(main.app) as client:
        yield client


def test_profile_customization_persists_and_preserves_unedited_images(client):
    default = client.get('/api/v1/profile').json()
    assert default['name'] == '慢慢出发的旅行者' and not default['has_avatar'] and not default['has_cover']
    assert client.get('/api/v1/profile/images/avatar').status_code == 404
    avatar = b'\xff\xd8\xffavatar'
    cover = b'\x89PNG\r\n\x1a\ncover'
    saved = client.put('/api/v1/profile', data={'name':'  小旅行家  ', 'bio':' 喜欢山和海 '},
                       files={'avatar':('avatar.jpg',avatar,'image/jpeg'), 'cover':('cover.png',cover,'image/png')})
    assert saved.status_code == 200
    result = saved.json()
    assert result['name'] == '小旅行家' and result['bio'] == '喜欢山和海'
    assert result['has_avatar'] and result['has_cover'] and result['revision']
    assert client.get('/api/v1/profile/images/avatar').content == avatar
    assert client.get('/api/v1/profile/images/cover').headers['content-type'] == 'image/png'
    assert client.get('/api/v1/profile/images/cover').content == cover
    assert client.get('/api/v1/profile').json() == result

    edited = client.put('/api/v1/profile', data={'name':'新的名字', 'bio':''}).json()
    assert edited['bio'] == '' and edited['has_avatar'] and edited['has_cover'] and edited['revision'] != result['revision']
    assert client.get('/api/v1/profile/images/avatar').content == avatar
    assert client.get('/api/v1/profile/images/cover').content == cover
    with TestClient(main.app) as restarted:
        assert restarted.get('/api/v1/profile').json() == edited


def test_profile_validates_atomically_and_can_restore_defaults(client):
    original = client.put('/api/v1/profile', data={'name':'旅行者', 'bio':'签名'},
                          files={'avatar':('a.jpg',b'\xff\xd8\xfforiginal','image/jpeg')}).json()
    bad = client.put('/api/v1/profile', data={'name':'错误修改', 'bio':'新签名'},
                     files={'cover':('fake.png',b'not a picture','image/png')})
    assert bad.status_code == 422 and client.get('/api/v1/profile').json() == original
    assert client.put('/api/v1/profile', data={'name':'  ', 'bio':''}).status_code == 422
    assert client.put('/api/v1/profile', data={'name':'x'*41, 'bio':''}).status_code == 422
    too_big = b'\xff\xd8\xff' + b'x' * (4 * 1024 * 1024)
    assert client.put('/api/v1/profile', data={'name':'旅行者'}, files={'avatar':('big.jpg',too_big,'image/jpeg')}).status_code == 413
    assert client.get('/api/v1/profile').json() == original
    reset = client.put('/api/v1/profile', data={'name':'旅行者','bio':'签名','remove_avatar':'true'}).json()
    assert not reset['has_avatar'] and client.get('/api/v1/profile/images/avatar').status_code == 404


def test_clearing_trips_does_not_erase_profile(client):
    saved = client.put('/api/v1/profile', data={'name':'阿遥','bio':'慢慢走'},
                       files={'cover':('c.jpg',b'\xff\xd8\xffcover','image/jpeg')}).json()
    assert client.delete('/api/v1/local-data').status_code == 200
    assert client.get('/api/v1/profile').json() == saved
    assert client.get('/api/v1/profile/images/cover').content == b'\xff\xd8\xffcover'
