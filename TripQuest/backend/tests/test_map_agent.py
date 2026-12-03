"""Model/Baidu fixtures are synthetic and use an isolated test database."""
import json
import pytest
from fastapi.testclient import TestClient
from app import main, map_agent


def poi(uid, name, lng=100.16, lat=25.69, city='大理市'):
    return {'provider':'baidu','uid':uid,'name':name,'address':'云南省大理市古城附近',
            'city':city,'lng':lng,'lat':lat,'coord_type':'BD09LL'}


AREA=poi('area','大理古城')
GATE=poi('gate','大理古城南门',100.161,25.691)


def call(name, **arguments):
    return {'role':'assistant','content':None,'tool_calls':[{'id':'call-'+name+str(len(json.dumps(arguments))),
        'type':'function','function':{'name':name,'arguments':json.dumps(arguments,ensure_ascii=False)}}]}


def script(monkeypatch, items, captured=None):
    queue=iter(items)
    async def model(messages):
        if captured is not None:
            captured.append(json.loads(json.dumps(messages)))
        return next(queue)
    monkeypatch.setattr(map_agent,'model_message',model)


def happy():
    return [call('search_map_places',keyword='大理古城',city='大理市'),
            call('search_nearby_places',keyword='城门',anchor_id='p1',radius_m=1000),
            call('verify_map_candidate',candidate_id='p2'),
            call('finish_navigation_resolution',candidate_id='p2',confidence='high',reason='以古城南门作为城墙附近暂定集合点，可修改')]


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(main,'DB_PATH',tmp_path/'map-agent.sqlite3')
    with TestClient(main.app) as client:
        yield client


def prepare(client):
    trip=client.get('/api/v1/trips').json()[0]
    trip['city']='大理';trip['travel_profile']={'transport':'walking'}
    trip['stops'][0]['name']='大理古城墙下';trip['stops'][0]['source_excerpt']='傍晚在大理古城墙下看日落'
    main.save(trip)
    return trip,f'/api/v1/trips/{trip["id"]}/navigation'


def tool_result(client,prefix,state,places):
    return client.post(prefix+'/agent/'+state['run_id']+'/result',json={'call_id':state['call']['id'],'places':places})


def test_function_calls_search_nearby_verify_and_atomic_commit(client,monkeypatch):
    captured=[];script(monkeypatch,happy(),captured)
    trip,prefix=prepare(client);stop=trip['stops'][0]
    state=client.post(prefix+'/agent',json={'stop_id':stop['id']}).json()
    assert state['call']['name']=='search_map_places'
    state=tool_result(client,prefix,state,[AREA]).json()
    assert state['call']['center']==AREA and state['call']['radius_m']==1000
    state=tool_result(client,prefix,state,[GATE]).json()
    assert state['call']['name']=='verify_map_candidate' and state['call']['center']==GATE
    state=tool_result(client,prefix,state,[GATE]).json()
    assert state['status']=='done' and state['place']==GATE and state['evidence']['map_calls']==3
    assert json.loads(captured[-1][-1]['content'])['verified'] is True
    body={'expected_updated_at':trip['updated_at'],'transport':'walking','stops':[
        {'stop_id':stop['id'],'source_name':stop['name'],'place':GATE,'reason':state['reason'], 'verification_run_id':state['run_id']}]}
    forged=json.loads(json.dumps(body));forged['stops'][0]['place']['lng']+=1
    assert client.post(prefix+'/resolve',json=forged).status_code==409
    saved=client.post(prefix+'/resolve',json=body)
    assert saved.status_code==200
    located=saved.json()['stops'][0]
    assert located['place']==GATE and located['navigation_evidence']['uid']=='gate'
    assert len(located['navigation_evidence']['trace'])==3


@pytest.mark.anyio
async def test_model_cannot_choose_without_verification_or_invent_coordinates(monkeypatch):
    captured=[]
    script(monkeypatch,[call('search_map_places',keyword='南门',city='大理市',lng=123,lat=12),
        call('finish_navigation_resolution',candidate_id='invented',confidence='high',reason='猜测坐标'),
        call('search_map_places',keyword='南门',city='大理市'),
        call('finish_navigation_resolution',candidate_id='p1',confidence='high',reason='未经回查'),
        call('verify_map_candidate',candidate_id='p1'),
        call('finish_navigation_resolution',candidate_id='p1',confidence='high',reason='现已回查')],captured)
    state=map_agent.new_run('test','古城墙下','大理',{'transport':'walking'},{})
    response=await map_agent.advance(state)
    assert response['call']['name']=='search_map_places' and state['map_calls']==1
    map_agent.accept_map_result(state,response['call']['id'],[GATE])
    response=await map_agent.advance(state)
    assert response['call']['name']=='verify_map_candidate'
    assert any('尚未成功回查' in m.get('content','') for m in captured[-1] if m['role']=='tool')
    map_agent.accept_map_result(state,response['call']['id'],[GATE])
    assert (await map_agent.advance(state))['place']==GATE


@pytest.mark.anyio
async def test_wrong_city_and_failed_uid_recheck_never_become_a_destination(monkeypatch):
    script(monkeypatch,[call('search_map_places',keyword='古城',city='成都'),
        call('search_map_places',keyword='南门',city='大理市'),call('verify_map_candidate',candidate_id='p1'),
        call('finish_navigation_resolution',candidate_id='p1',confidence='high',reason='错误采用'),
        call('finish_navigation_resolution',candidate_id=None,confidence='low',reason='回查没有匹配同一UID',question='你指的是哪段城墙？')])
    state=map_agent.new_run('test','古城墙下','大理',{'transport':'walking'},{})
    response=await map_agent.advance(state)
    assert response['call']['city']=='大理市'
    map_agent.accept_map_result(state,response['call']['id'],[GATE,poi('foreign','南门',city='成都')])
    assert len(state['candidates'])==1
    response=await map_agent.advance(state)
    map_agent.accept_map_result(state,response['call']['id'],[poi('different','大理古城南门',100.161,25.691)])
    result=await map_agent.advance(state)
    assert result['place'] is None and result['question'].count('？')==1


@pytest.mark.anyio
async def test_search_budget_is_bounded_when_maps_have_no_results(monkeypatch):
    count=0
    async def model(messages):
        nonlocal count
        count+=1
        return call('search_map_places',keyword='城墙入口'+str(count),city='大理市')
    monkeypatch.setattr(map_agent,'model_message',model)
    state=map_agent.new_run('test','城墙下','大理',{'transport':'walking'},{})
    for _ in range(map_agent.MAX_MAP_CALLS):
        response=await map_agent.advance(state)
        assert response['status']=='tool'
        map_agent.accept_map_result(state,response['call']['id'],[])
    result=await map_agent.advance(state)
    assert result['status']=='done' and result['place'] is None and state['map_calls']==8


def test_stale_duplicate_and_reset_tool_runs_are_rejected(client,monkeypatch):
    trip,prefix=prepare(client);script(monkeypatch,happy())
    state=client.post(prefix+'/agent',json={'stop_id':trip['stops'][0]['id']}).json()
    path=prefix+'/agent/'+state['run_id']+'/result'
    assert client.post(path,json={'call_id':'wrong','places':[AREA]}).status_code==409
    assert tool_result(client,prefix,state,[AREA]).status_code==200
    assert tool_result(client,prefix,state,[AREA]).status_code==409
    changed=main.load(trip['id']);changed['title']='changed';main.save(changed)
    assert client.post(path,json={'call_id':'wrong','places':[]}).status_code==409
    client.delete('/api/v1/local-data')
    with main.connection() as con:
        assert con.execute('SELECT COUNT(*) FROM navigation_runs').fetchone()[0]==0
    assert client.post(path,json={'call_id':'wrong','places':[]}).status_code==409


def test_deletion_during_model_turn_does_not_restore_tool_context(client,monkeypatch):
    trip,prefix=prepare(client)
    async def delayed(messages):
        main.delete_archives(trip['id'])
        return happy()[0]
    monkeypatch.setattr(map_agent,'model_message',delayed)
    assert client.post(prefix+'/agent',json={'stop_id':trip['stops'][0]['id']}).status_code==409
    with main.connection() as con:
        assert con.execute('SELECT COUNT(*) FROM navigation_runs').fetchone()[0]==0


@pytest.mark.anyio
async def test_provider_without_function_calls_stops_early_and_never_claims_verified_poi(monkeypatch):
    turns=0
    async def text_only(messages):
        nonlocal turns
        turns+=1
        return {'role':'assistant','content':'我觉得可以去南门'}
    monkeypatch.setattr(map_agent,'model_message',text_only)
    state=map_agent.new_run('test','古城墙下','大理',{'transport':'walking'},{})
    result=await map_agent.advance(state)
    assert turns==2 and result['place'] is None and state['map_calls']==0
    assert '未发起地图工具调用' in result['reason']


@pytest.mark.anyio
async def test_village_can_never_replace_city_wall_even_after_provider_identity_recheck(monkeypatch):
    script(monkeypatch,[call('search_map_places',keyword='古城墙',city='大理市'),
        call('verify_map_candidate',candidate_id='p1'),
        call('finish_navigation_resolution',candidate_id='p1',confidence='high',reason='不应采用村庄'),
        call('finish_navigation_resolution',candidate_id=None,confidence='low',reason='地图候选是村庄，不是城墙')])
    state=map_agent.new_run('test','古城墙下','大理',{'transport':'walking'},{})
    response=await map_agent.advance(state)
    village=poi('village','古城村')
    map_agent.accept_map_result(state,response['call']['id'],[village])
    response=await map_agent.advance(state)
    map_agent.accept_map_result(state,response['call']['id'],[village])
    result=await map_agent.advance(state)
    assert result['place'] is None


def test_atomic_navigation_save_never_overwrites_a_newer_manual_edit(client):
    from fastapi import HTTPException
    trip,_=prepare(client)
    old_version=trip['updated_at']
    newer=main.load(trip['id']);newer['title']='我刚修改的版本';main.save(newer)
    with pytest.raises(HTTPException) as error:
        main.save(trip,require_existing=True,expected_updated_at=old_version)
    assert error.value.status_code==409
    assert main.load(trip['id'])['title']=='我刚修改的版本'
