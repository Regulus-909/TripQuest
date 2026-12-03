"""Legacy server-AK boundary, not used by the browser-AK map integration.

Actual LLM map tools live in map_agent.py; the browser executes Baidu JSAPI
search and recheck commands and returns POI evidence. Route geometry is also
computed with JSAPI. These server stubs must never substitute mock road data.
"""
import os

BAIDU_SERVER_AK = os.getenv('BAIDU_SERVER_AK', '')


def search_places(keyword: str, city: str):
    raise NotImplementedError('地图 API 尚未接入，Demo 仅支持手动确认地点')


def get_walking_route(origin, destination):
    raise NotImplementedError('地图 API 尚未接入，不能返回真实路线')


def build_navigation_uri(destination):
    raise NotImplementedError('需要先接入并确认真实 POI 和坐标')
