from copy import deepcopy
import json
import pytest
from fastapi.testclient import TestClient
from app import main, chat, navigation


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'review.sqlite3')
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': '', 'LLM_BASE_URL': '', 'LLM_MODEL': ''})
    with TestClient(main.app) as client:
        yield client


def begin(client):
    trip = client.post('/api/v1/demo').json()
    base = '/api/v1/trips/' + trip['id']
    review = client.post(base + '/review').json()
    return trip, base, review, '/api/v1/conversations/' + review['id']


def test_review_waits_for_answers_preserving_source_and_plan(client, monkeypatch):
    trip, base, review, convo = begin(client)
    assert review['profile']['transport'] is None and '建议' in review['messages'][0]['content']
    assert review['messages'][0]['content'].count('？') == 1 and '小孩' not in review['messages'][0]['content']
    assert client.post(convo + '/trip').status_code == 409
    assert client.post(base + '/review').json()['id'] == review['id']
    captured = {}
    async def ask(messages, plan, context):
        captured.update(context)
        return chat.ModelReply(reply='你们带小孩吗？', profile=chat.TravelProfile(transport='walking')), 'live'
    monkeypatch.setattr(chat, 'reply', ask)
    response = client.post(convo + '/messages', json={'content': '主要步行'}).json()
    assert response['plan'] == review['plan']
    assert response['profile']['transport'] == 'walking' and not response['review_ready']
    assert captured['original_guide'] == trip['content']
    assert client.get(convo).json()['plan'] == review['plan']
    assert client.post(convo + '/trip').status_code == 409


def test_review_creates_adjusted_draft_without_overwriting_original(client, monkeypatch):
    trip, base, review, convo = begin(client)
    before = client.get(base).json()
    plan = deepcopy(review['plan'])
    plan['days'][0]['stops'][0]['duration_minutes'] = 90
    async def answer(*args):
        return chat.ModelReply(reply='按亲子轻松节奏调整好了。', plan=chat.PlanSuggestion.model_validate(plan),
            profile=chat.TravelProfile(transport='driving', children=True, child_ages='5岁', pace='轻松'),
            review_ready=True, review_changes=['第一站延长至90分钟，留出亲子休息时间']), 'live'
    monkeypatch.setattr(chat, 'reply', answer)
    reviewed = client.post(convo + '/messages', json={'content': '自驾带5岁小孩，轻松一点'}).json()
    assert reviewed['review_ready']
    updated = client.post(convo + '/trip').json()
    assert updated['id'] != trip['id'] and updated['source_trip_id'] == trip['id']
    assert updated['travel_profile']['transport'] == 'driving' and updated['stops'][0]['duration_minutes'] == 90
    assert updated['content'] == trip['content'] and updated['review_changes']
    assert client.get(base).json() == before
    assert client.post(convo + '/trip').json()['id'] == updated['id']


def test_tentative_plan_does_not_require_all_personal_preferences(client, monkeypatch):
    _, _, review, convo = begin(client)
    async def incomplete(*args):
        return chat.ModelReply(reply='先给你一版轻松草案，同行成员未知，后续可调整。', plan=chat.PlanSuggestion.model_validate(review['plan']),
            profile=chat.TravelProfile(transport='walking'), assumptions=['同行成员尚未明确'], review_ready=True), 'live'
    monkeypatch.setattr(chat, 'reply', incomplete)
    result = client.post(convo + '/messages', json={'content': '步行'}).json()
    assert result['review_ready'] and result['profile']['children'] is None
    assert client.post(convo + '/trip').status_code == 200


def test_review_failure_preserves_context(client, monkeypatch):
    _, _, review, convo = begin(client)
    async def fail(*args): raise RuntimeError('private-error')
    monkeypatch.setattr(chat, 'reply', fail)
    response = client.post(convo + '/messages', json={'content': '自驾'})
    assert response.status_code == 502 and 'private-error' not in response.text
    assert client.get(convo).json()['messages'] == review['messages']
    assert client.get(convo).json()['plan'] == review['plan']


def fake_selector(monkeypatch, payload):
    monkeypatch.setattr(chat, 'settings', lambda: {'LLM_API_KEY': 'test', 'LLM_BASE_URL': 'https://model.invalid/v1', 'LLM_MODEL': 'test'})
    class Response:
        def raise_for_status(self): pass
        def json(self): return {'choices': [{'message': {'content': json.dumps(payload)}}]}
    class FakeClient:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, *args, **kwargs): return Response()
    monkeypatch.setattr(navigation.httpx, 'AsyncClient', FakeClient)


@pytest.mark.anyio
async def test_navigation_never_invents_endpoints_or_uses_inappropriate_area(monkeypatch):
    candidates = [{'uid': 'area', 'name': '大理古城', 'city': '大理市', 'address': '大理市'},
                  {'uid': 'gate', 'name': '大理古城南门', 'city': '大理市', 'address': '大理市'},
                  {'uid': 'parking', 'name': '大理古城南门停车场', 'city': '大理市', 'address': '大理市'}]
    for index, confidence, mode, expected in [(1,'high','walking',1),(1,'high','driving',None),
            (0,'high','walking',None),(2,'high','driving',2),(999,'high','walking',None),(1,'low','walking',None)]:
        fake_selector(monkeypatch, {'candidate_index': index, 'confidence': confidence, 'reason': '地图候选判断，开放状态待核实'})
        result = await navigation.choose('大理古城', '大理', {'transport': mode}, candidates, [])
        assert result['place'] == (candidates[expected] if expected is not None else None)
    fake_selector(monkeypatch, {'candidate_index': 1, 'confidence': 'high', 'reason': '同名异地'})
    assert (await navigation.choose('大理古城', '成都', {'transport': 'walking'}, candidates, []))['place'] is None


def test_navigation_requires_profile_and_searches_for_mode_specific_endpoint(client):
    trip, base, _, _ = begin(client)
    body = {'stop_id': trip['stops'][0]['id']}
    assert client.post(base + '/navigation/queries', json=body).status_code == 409
    saved = main.load(trip['id']);saved['travel_profile'] = {'transport': 'driving', 'children': False};main.save(saved)
    assert '停车场' in client.post(base + '/navigation/queries', json=body).json()['queries'][0]
    assert client.post(base + '/navigation/queries', json={'origin_name': ''}).status_code == 422
    assert client.post(base + '/navigation/queries', json={'origin_name': '我的酒店'}).json()['queries'] == ['我的酒店']


def test_upload_starts_questions_in_same_conversation_before_planning(client, monkeypatch):
    text = '# 成都两日\n第一天：人民公园\n第二天：文殊院'
    doc = client.post('/api/v1/documents', files={'file': ('攻略.md', text.encode())}).json()['document_id']
    response = client.post(f'/api/v1/documents/{doc}/conversation')
    assert response.status_code == 200
    convo = response.json()
    assert convo['source_document_id'] == doc and convo['plan'] is None
    assert '暂定方案' in convo['messages'][0]['content']
    assert convo['messages'][0]['content'].count('？') == 1 and '小孩' not in convo['messages'][0]['content']
    assert client.post(f'/api/v1/documents/{doc}/conversation').json()['id'] == convo['id']
    captured = {}
    async def answer(messages, previous, context):
        captured.update(context)
        return chat.ModelReply(reply='按亲子步行节奏安排好了。', plan=chat.PlanSuggestion.model_validate({
            'title': '成都两日', 'city': '成都', 'days': [
                {'day_number': i+1, 'title': name, 'city': '成都', 'stops': [{'name': name, 'duration_minutes': 90, 'tasks': ['散步']}]}
                for i,name in enumerate(['人民公园','文殊院'])]}),
            profile=chat.TravelProfile(transport='walking', children=True, child_ages='5岁', start_from_first_stop=True),
            review_ready=True, review_changes=['每天一站，按亲子节奏安排']), 'live'
    monkeypatch.setattr(chat, 'reply', answer)
    base = '/api/v1/conversations/' + convo['id']
    reviewed = client.post(base + '/messages', json={'content': '步行，带5岁小孩，从第一站开始'}).json()
    assert reviewed['review_ready'] and captured['original_guide'] == text
    trip = client.post(base + '/trip').json()
    assert trip['content'] == text and trip['document_id'] == doc
    assert trip['travel_profile']['start_from_first_stop'] and all(s['confirmed'] for s in trip['stops'])


def test_auto_resolution_updates_only_navigation_and_rejects_stale_or_manual_overwrites(client):
    trip = client.post('/api/v1/demo').json()
    trip['travel_profile'] = {'transport': 'walking', 'children': False}
    trip['stops'][0].update(duration_minutes=135, period='afternoon', order_locked=True)
    main.save(trip)
    base = '/api/v1/trips/' + trip['id']
    stop = trip['stops'][0]
    target = {'uid':'gate','name':'公园南门','address':'成都市','city':'成都','lng':104.01,'lat':30.65}
    body = {'transport':'walking','expected_updated_at':trip['updated_at'], 'stops':[
        {'stop_id':stop['id'],'source_name':stop['name'],'place':target,'reason':'地图入口候选'}]}
    response = client.post(base + '/navigation/resolve', json=body)
    assert response.status_code == 200
    saved = response.json()['stops'][0]
    assert saved['confirmed'] and (saved['duration_minutes'],saved['period'],saved['order_locked']) == (135,'afternoon',True)
    assert client.post(base + '/navigation/resolve', json=body).status_code == 409
    trip = main.load(trip['id']);trip['stops'][0]['navigation_manual'] = True;main.save(trip)
    body['expected_updated_at'] = trip['updated_at']
    assert client.post(base + '/navigation/resolve', json=body).status_code == 409
    assert client.get(base).json()['stops'][0]['place'] == saved['place']


def test_intake_is_one_topic_per_turn_and_remembers_previous_answers(client, monkeypatch):
    _, _, _, convo = begin(client)
    replies = [
        chat.ModelReply(reply='带小孩吗？几岁？要推车吗？', profile=chat.TravelProfile(transport='driving')),
        chat.ModelReply(reply='几岁？想轻松还是紧凑？', profile=chat.TravelProfile(transport=None, children=True)),
        chat.ModelReply(reply='想轻松些吗？从哪出发？', profile=chat.TravelProfile(child_ages='5岁')),
    ]
    async def answer(*args): return replies.pop(0), 'live'
    monkeypatch.setattr(chat, 'reply', answer)
    first = client.post(convo+'/messages', json={'content':'自驾'}).json()
    assert first['messages'][-1]['content'] == '带小孩吗？'
    second = client.post(convo+'/messages', json={'content':'带一个小孩'}).json()
    assert second['profile']['transport'] == 'driving'
    assert second['messages'][-1]['content'] == '几岁？'
    third = client.post(convo+'/messages', json={'content':'5岁'}).json()
    assert third['messages'][-1]['content'].count('？') == 1
    assert '轻松' in third['messages'][-1]['content'] and '出发' not in third['messages'][-1]['content']



def test_extra_model_questions_do_not_reach_user():
    assert chat.one_question_reply('好的，明白了。\n1. 你更喜欢自然风景吗？\n2. 需要安排餐厅吗？') == '好的，明白了。\n你更喜欢自然风景吗？'


def test_unanswered_legacy_checklist_is_replaced_without_losing_history(client):
    _, _, review, convo = begin(client)
    stored = main.get_conversation(review['id'])
    stored.pop('intake_version', None)
    stored['messages'][0]['content'] = '怎么出行？带孩子吗？几岁？从哪里出发？'
    main.save_conversation(stored)
    restored = client.get(convo).json()
    assert len(restored['messages']) == 1 and restored['messages'][0]['content'].count('？') == 1
    assert '比较方案' in restored['messages'][0]['content'] and '孩子' not in restored['messages'][0]['content']


def test_request_for_recommendation_is_answered_not_replaced_by_missing_field(client, monkeypatch):
    _, _, _, convo = begin(client)
    advice = '不用先固定交通方式。先按相邻地点组成小片区，远距离衔接再比较其他方式；具体费用和可达性需核验。你更看重省钱还是省心？'
    async def suggest(*args):
        return chat.ModelReply(reply=advice, profile=chat.TravelProfile(transport_decision='delegated'),
            assumptions=['先按片区讨论组合出行，尚未确认交通方案']), 'live'
    monkeypatch.setattr(chat, 'reply', suggest)
    result = client.post(convo+'/messages', json={'content':'没有固定的出行方式，有什么好的方案吗'}).json()
    assert result['messages'][-1]['content'] == advice
    assert result['profile']['transport'] is None and result['profile']['transport_decision'] == 'delegated'
    assert '主要想怎么出行' not in result['messages'][-1]['content']


def test_vague_reply_can_get_a_draft_without_inventing_confirmed_preferences(client, monkeypatch):
    _, _, review, convo = begin(client)
    async def suggest(*args):
        return chat.ModelReply(reply='我先给你一版留有休息余量的轻松草案，不喜欢的地方再改。',
            plan=chat.PlanSuggestion.model_validate(review['plan']), review_ready=True,
            profile=chat.TravelProfile(transport_decision='undecided'), assumptions=['轻松节奏是暂定建议，尚未确认']), 'live'
    monkeypatch.setattr(chat, 'reply', suggest)
    response=client.post(convo+'/messages',json={'content':'没想好，随便玩玩'}).json()
    assert response['review_ready'] and response['profile']['transport'] is None and response['profile']['children'] is None
    trip=client.post(convo+'/trip').json()
    assert trip['assumptions'] == ['轻松节奏是暂定建议，尚未确认']
    assert trip['travel_profile']['transport'] is None and trip['travel_profile']['pace'] == ''


def test_initial_live_upload_reads_guide_and_proposes_before_interrogating(client, monkeypatch):
    text='# 成都两日\n第一天人民公园，第二天文殊院'
    doc=client.post('/api/v1/documents',files={'file':('guide.md',text.encode())}).json()['document_id']
    captured={}
    monkeypatch.setattr(chat,'mode',lambda:'live')
    async def suggest(messages,plan,context):
        captured.update(context)
        return chat.ModelReply(reply='可以保留两天各一条主线，先留出休息时间，交通方式不必现在固定。',
            profile=chat.TravelProfile(transport='driving'), assumptions=['节奏暂按轻松考虑']), 'live'
    monkeypatch.setattr(chat,'reply',suggest)
    response=client.post(f'/api/v1/documents/{doc}/conversation').json()
    assert captured['original_guide']==text and captured['initial_upload']
    assert response['messages'][0]['content'].startswith('可以保留两天')
    assert response['profile']['transport'] is None  # author's/modeled choices are not the user's choices
    assert client.get('/api/v1/conversations/'+response['id']).json()['messages']==response['messages']


def test_single_question_filter_preserves_advice_after_a_followup():
    text='可以先按轻松节奏安排。你更喜欢自然风景吗？要不要购物？不论选择哪种，都留出午间休息。'
    result=chat.one_question_reply(text)
    assert result.count('？')==1 and '午间休息' in result and '轻松节奏' in result


@pytest.mark.anyio
async def test_llm_rewrites_vague_place_using_day_and_original_context(monkeypatch):
    fake_selector(monkeypatch, {'city': '大理市', 'area': '古城南侧', 'queries': ['大理古城南门'],
        'confidence': 'medium', 'reason': '原文下午在古城慢逛，暂以南门作为片区集合点，不是已选定咖啡馆。'})
    result = await navigation.plan_search('古城慢逛或咖啡馆休整', '大理', {'transport':'walking'},
        {'day_title':'苍山与古城', 'source_excerpt':'下午回大理古城休息'})
    assert result['city'] == '大理市' and result['queries'] == ['大理古城南门']
    assert '不是已选定咖啡馆' in result['reason']


@pytest.mark.anyio
async def test_llm_region_must_match_known_city_or_explicit_guide_evidence(monkeypatch):
    fake_selector(monkeypatch, {'city':'成都', 'queries':['黄龙溪古镇南门'], 'confidence':'high', 'reason':'模型判断'})
    assert not (await navigation.plan_search('古城附近', '大理', {}, {}))['queries']
    assert not (await navigation.plan_search('古城附近', '待填写', {}, {}))['queries']
    result = await navigation.plan_search('古镇附近', '待填写', {}, {'source_excerpt':'成都黄龙溪古镇'})
    assert result['city']=='成都' and result['queries']==['黄龙溪古镇南门']


@pytest.mark.anyio
async def test_llm_retry_filters_failed_queries_and_low_confidence_asks_one_question(monkeypatch):
    fake_selector(monkeypatch, {'city':'大理市','queries':['古城附近','大理古城南门'], 'confidence':'high','reason':'换用明确入口'})
    result=await navigation.plan_search('古城附近','大理',{}, {},failed_queries=['古城附近'])
    assert result['queries']==['大理古城南门']
    fake_selector(monkeypatch, {'city':'大理市','queries':['某酒店'], 'confidence':'low','reason':'没有酒店名', 'question':'你住的酒店叫什么名字？'})
    result=await navigation.plan_search('我的酒店','大理',{}, {},origin=True)
    assert result['queries']==[] and result['question']=='你住的酒店叫什么名字？'


def test_navigation_search_receives_correct_day_and_guide_context(client, monkeypatch):
    trip=client.post('/api/v1/demo').json();base='/api/v1/trips/'+trip['id']
    saved=main.load(trip['id']);saved['travel_profile']={'transport':'walking'};main.save(saved)
    captured={}
    async def planned(name,city,profile,context,origin,failed,candidates):
        captured.update(context)
        assert failed==['旧关键词']
        return {'queries':['明确入口'], 'city':city, 'reason':'模型区域判断', 'question':''}
    monkeypatch.setattr(navigation,'plan_search',planned)
    response=client.post(base+'/navigation/queries',json={'stop_id':trip['stops'][0]['id'],'failed_queries':['旧关键词']})
    assert response.status_code==200 and response.json()['queries']==['明确入口']
    assert captured['day_number']==1 and captured['source_excerpt']==trip['stops'][0]['source_excerpt']
    assert captured['original_guide']==trip['content']


def test_selected_search_region_is_used_for_candidates_and_foreign_city_is_rejected(client, monkeypatch):
    trip=client.post('/api/v1/demo').json();base='/api/v1/trips/'+trip['id']
    saved=main.load(trip['id']);saved['travel_profile']={'transport':'walking'}
    saved['city']='待填写';saved['content']='成都黄龙溪古镇慢游';main.save(saved)
    captured={}
    async def choose(name,city,profile,candidates,neighbors,origin,context):
        captured['city']=city
        return {'place':None,'reason':'地图尚未返回具体入口'}
    monkeypatch.setattr(navigation,'choose',choose)
    body={'stop_id':trip['stops'][0]['id'],'search_city':'成都'}
    assert client.post(base+'/navigation/recommend',json=body).status_code==200
    assert captured['city']=='成都'
    body['search_city']='北京'
    assert client.post(base+'/navigation/recommend',json=body).status_code==409


def test_routing_review_uses_actual_gap_and_continues_context_after_answer(client, monkeypatch):
    trip = client.post('/api/v1/demo').json()
    base = '/api/v1/trips/' + trip['id']
    captured = []
    async def answer(messages, previous, context):
        captured.append(context)
        if len(captured) == 1:
            return chat.ModelReply(reply='中山陵的入口还不能确定。你想从哪片区域出发？还想带小孩吗？'), 'live'
        return chat.ModelReply(reply='明白，我会按你的出发地点重新核查。', profile=chat.TravelProfile(start_location='南京南站'),
            plan=chat.PlanSuggestion.model_validate(previous), review_ready=True), 'live'
    monkeypatch.setattr(chat, 'reply', answer)
    review = client.post(base + '/routing-review', json={'day_number':1,'questions':'中山陵：起点尚未确定'} )
    assert review.status_code == 200
    conversation = review.json()
    assert conversation['routing_issues'] == '中山陵：起点尚未确定'
    assert conversation['messages'][-1]['content'].count('？') == 1
    assert conversation['review_ready'] is False
    assert captured[0]['routing_issues'] == '中山陵：起点尚未确定'
    response=client.post('/api/v1/conversations/'+conversation['id']+'/messages',json={'content':'从南京南站出发'})
    assert response.status_code == 200 and response.json()['review_ready']
    assert captured[1]['routing_issues'] == '中山陵：起点尚未确定'
    assert response.json()['profile']['start_location']=='南京南站'
    new_trip=client.post('/api/v1/conversations/'+conversation['id']+'/trip')
    assert new_trip.status_code==200 and new_trip.json()['travel_profile']['start_location']=='南京南站'
    assert not new_trip.json()['days'][0]['route']
    assert client.get(base).json()['stops'] == trip['stops']


def test_routing_question_fallback_keeps_original_plan_when_llm_fails(client, monkeypatch):
    trip=client.post('/api/v1/demo').json()
    async def failure(*args): raise RuntimeError('private key')
    monkeypatch.setattr(chat,'reply',failure)
    response=client.post('/api/v1/trips/'+trip['id']+'/routing-review',json={'day_number':1,'questions':'公园：请补充所在区域'})
    assert response.status_code==200
    assert '公园：请补充所在区域' in response.json()['messages'][-1]['content']
    assert 'private key' not in response.text
    assert response.json()['plan'] is not None


def test_new_routing_draft_preserves_existing_day_origin_and_verified_places(client, monkeypatch):
    trip=client.post('/api/v1/demo').json()
    saved=main.load(trip['id'])
    saved['days']=[{'day_number':1,'title':'当天','city':'南京','summary':'','status':'draft','mode':'original','route':None,
                    'origin':{'name':'南京站','x':1,'y':1,'place':{'provider':'baidu','uid':'station','name':'南京站','address':'南京市','city':'南京','lng':118.8,'lat':32.1,'coord_type':'BD09LL'}}}]
    saved['travel_profile']={'transport':'walking'}
    saved['stops'][0]['navigation_evidence']={'provider':'baidu-browser-jsapi','uid':'poi','checked_at':'2026-11-29'}
    main.save(saved)
    async def answer(messages,previous,context):
        return chat.ModelReply(reply='请问你希望从哪个区域游览？',plan=chat.PlanSuggestion.model_validate(previous),review_ready=True), 'live'
    monkeypatch.setattr(chat,'reply',answer)
    review=client.post('/api/v1/trips/'+trip['id']+'/routing-review',json={'day_number':1,'questions':'景点：入口尚不明确'}).json()
    response=client.post('/api/v1/conversations/'+review['id']+'/messages',json={'content':'选择南门'}).json()
    created=client.post('/api/v1/conversations/'+review['id']+'/trip').json()
    assert response['review_ready']
    assert created['days'][0]['origin']['place']['uid']=='station'
    assert created['stops'][0]['navigation_evidence']==saved['stops'][0]['navigation_evidence']
    body=main.NavigationRequest(stop_id=created['stops'][0]['id'],route_transport='walking')
    assert '选择南门' in main.navigation_guide_context(created,body)['traveler_clarifications']
