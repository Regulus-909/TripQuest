from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from io import BytesIO
from copy import deepcopy
import json
import hashlib
import math
import re
import sqlite3
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, UploadFile, HTTPException, BackgroundTasks, Form, File
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, model_validator
from typing import Literal
from pypdf import PdfReader
from .algorithms import shortest_path, optimize_order
from . import chat, guide_planner, navigation, map_agent, journal
from .trip_days import get_day, stops_on_day, sync_status, require_editable, invalidate_day
from .docx_reader import extract_docx, ExpandedDocumentTooLarge

DB_PATH = Path(__file__).resolve().parent.parent / 'tripquest.sqlite3'


@contextmanager
def connection():
    con = sqlite3.connect(DB_PATH)
    con.execute('PRAGMA foreign_keys=ON')
    con.execute('CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, filename TEXT, content TEXT)')
    con.execute('CREATE TABLE IF NOT EXISTS trips (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    con.execute('CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    con.execute('CREATE TABLE IF NOT EXISTS app_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
    con.execute('CREATE TABLE IF NOT EXISTS navigation_runs (id TEXT PRIMARY KEY, trip_id TEXT NOT NULL, payload TEXT NOT NULL, revision INTEGER NOT NULL, created_at REAL NOT NULL)')
    con.execute('CREATE TABLE IF NOT EXISTS journal_photos (id TEXT PRIMARY KEY, trip_id TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL, caption TEXT NOT NULL, day_number INTEGER NOT NULL, created_at TEXT NOT NULL)')
    con.execute('CREATE TABLE IF NOT EXISTS journals (trip_id TEXT PRIMARY KEY, status TEXT NOT NULL, content TEXT NOT NULL, error TEXT NOT NULL, used_photos INTEGER NOT NULL, job_id TEXT NOT NULL)')
    con.execute('CREATE TABLE IF NOT EXISTS user_profile (id INTEGER PRIMARY KEY CHECK(id=1), name TEXT NOT NULL, bio TEXT NOT NULL, avatar_mime TEXT, avatar_data BLOB, cover_mime TEXT, cover_data BLOB, revision TEXT NOT NULL)')
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def save(trip, require_existing=False, expected_updated_at=None):
    trip['updated_at'] = datetime.now(timezone.utc).isoformat()
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        existing = con.execute('SELECT payload FROM trips WHERE id=?', (trip['id'],)).fetchone()
        if require_existing and not existing:
            raise HTTPException(409, '这段旅程已删除或重置，请重新开始')
        if expected_updated_at is not None and (not existing or json.loads(existing[0])['updated_at'] != expected_updated_at):
            raise HTTPException(409, '行程已在核查期间修改，未覆盖你最新的地点选择')
        for field, table in [('document_id', 'documents'), ('conversation_id', 'conversations'), ('review_conversation_id', 'conversations')]:
            if trip.get(field) and not con.execute(f'SELECT 1 FROM {table} WHERE id=?', (trip[field],)).fetchone():
                raise HTTPException(409, '关联攻略或对话已清空，请重新开始')
        con.execute('INSERT OR REPLACE INTO trips VALUES (?,?)', (trip['id'], json.dumps(trip, ensure_ascii=False)))
    return trip


def load(trip_id):
    with connection() as con:
        row = con.execute('SELECT payload FROM trips WHERE id=?', (trip_id,)).fetchone()
    if not row:
        raise HTTPException(404, '这段旅程不存在')
    return json.loads(row[0])


def uid():
    return uuid.uuid4().hex


def new_stop(name, index, excerpt=''):
    positions = [(65, 23), (47, 43), (40, 68), (29, 82), (73, 64), (20, 34), (82, 82), (30, 17)]
    x, y = positions[index % len(positions)]
    return {'id': uid(), 'name': name, 'original_order': index, 'plan_order': index,
            'period': None, 'duration_minutes': 40, 'order_locked': False,
            'source_excerpt': excerpt, 'status': 'pending', 'confirmed': False,
            'address': '', 'x': x, 'y': y,
            'tasks': [{'id': uid(), 'description': '留意沿途风景，记录喜欢的一刻', 'completed': False}]}


def make_trip(title, stops, content='', filename='手动创建', city='待填写'):
    return {'id': uid(), 'title': title, 'city': city, 'status': 'draft', 'stops': stops,
            'origin': {'name': '河岸旅店', 'x': 77, 'y': 12}, 'content': content,
            'filename': filename, 'mode': 'original', 'route': None, 'provider': 'demo',
            'created_at': datetime.now(timezone.utc).isoformat()}


def sample_trip():
    content = '# 沿河的小小发现\n城市：慢游城\n1. 河畔步道：沿着河岸散步，拍一张风景照\n2. 街角书店：逛逛旅行书架，找一本喜欢的书\n3. 观景台：看落日，记录此刻的心情\n4. 林间花园：找一片树荫，听一会儿鸟鸣'
    names = ['河畔步道', '街角书店', '观景台', '林间花园']
    tasks = [['沿着河岸散步', '拍一张风景照'], ['逛逛旅行书架', '找一本喜欢的书'], ['看落日', '记录此刻的心情'], ['找一片树荫', '听一会儿鸟鸣']]
    stops = []
    for i, name in enumerate(names):
        stop = new_stop(name, i, content.splitlines()[i + 2])
        stop.update(confirmed=True, address=['滨河路 88 号', '林荫路 26 号', '清河路 199 号', '花园路 12 号'][i] + ' · 示例地址')
        stop['tasks'] = [{'id': uid(), 'description': t, 'completed': False} for t in tasks[i]]
        stops.append(stop)
    return make_trip('沿河的小小发现', stops, content, '沿河漫游.md', '慢游城 · 示例城市')


@asynccontextmanager
async def lifespan(app):
    with connection() as con:
        initialized = con.execute("SELECT 1 FROM app_state WHERE key='initialized'").fetchone()
        empty = not con.execute('SELECT id FROM trips LIMIT 1').fetchone()
        con.execute("INSERT OR IGNORE INTO app_state VALUES ('initialized', '1')")
    if empty and not initialized:
        save(sample_trip())
    yield


app = FastAPI(title='TripQuest Demo', lifespan=lifespan)


@app.exception_handler(HTTPException)
async def error_handler(request, exc):
    return JSONResponse(status_code=exc.status_code, content={'error': {'message': exc.detail}})


@app.get('/api/v1/health')
def health():
    return {'status': 'ok', 'map_mode': 'demo', 'parser_mode': 'llm' if chat.mode() == 'live' else 'offline'}


DEFAULT_PROFILE = {'name': '慢慢出发的旅行者', 'bio': '以游客身份，收藏每一段小小的冒险。',
                   'has_avatar': False, 'has_cover': False, 'revision': ''}


def profile_data(row):
    return {'name': row[0], 'bio': row[1], 'has_avatar': bool(row[2]),
            'has_cover': bool(row[3]), 'revision': row[4]} if row else dict(DEFAULT_PROFILE)


@app.get('/api/v1/profile')
def get_profile():
    with connection() as con:
        row = con.execute('SELECT name,bio,avatar_data IS NOT NULL,cover_data IS NOT NULL,revision FROM user_profile WHERE id=1').fetchone()
    return profile_data(row)


async def read_profile_image(file: UploadFile | None):
    if file is None:
        return None
    data = await file.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(413, '每张图片不能超过 4MB。')
    mime = ('image/jpeg' if data.startswith(b'\xff\xd8\xff') else 'image/png' if data.startswith(b'\x89PNG\r\n\x1a\n')
            else 'image/webp' if data.startswith(b'RIFF') and data[8:12] == b'WEBP' else '')
    if not mime:
        raise HTTPException(422, '请选择 JPG、PNG 或 WebP 图片。')
    return mime, data


@app.put('/api/v1/profile')
async def update_profile(name: str = Form(max_length=40), bio: str = Form(default='', max_length=160),
                         avatar: UploadFile | None = File(default=None), cover: UploadFile | None = File(default=None),
                         remove_avatar: bool = Form(default=False), remove_cover: bool = Form(default=False)):
    name = name.strip()
    if not name:
        raise HTTPException(422, '请填写名字。')
    new_avatar, new_cover = await read_profile_image(avatar), await read_profile_image(cover)
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        old = con.execute('SELECT avatar_mime,avatar_data,cover_mime,cover_data FROM user_profile WHERE id=1').fetchone() or (None, None, None, None)
        avatar_mime, avatar_data = new_avatar if new_avatar else ((None, None) if remove_avatar else old[:2])
        cover_mime, cover_data = new_cover if new_cover else ((None, None) if remove_cover else old[2:])
        revision = uid()
        con.execute('INSERT OR REPLACE INTO user_profile VALUES (1,?,?,?,?,?,?,?)',
                    (name, bio.strip(), avatar_mime, avatar_data, cover_mime, cover_data, revision))
    return {'name': name, 'bio': bio.strip(), 'has_avatar': bool(avatar_data), 'has_cover': bool(cover_data), 'revision': revision}


@app.get('/api/v1/profile/images/{kind}')
def profile_image(kind: Literal['avatar', 'cover']):
    with connection() as con:
        row = con.execute('SELECT avatar_mime,avatar_data,cover_mime,cover_data FROM user_profile WHERE id=1').fetchone()
    image = row[:2] if row and kind == 'avatar' else row[2:] if row else (None, None)
    if not image[1]:
        raise HTTPException(404, '尚未设置图片')
    return Response(content=image[1], media_type=image[0], headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'})


@app.get('/api/v1/trips')
def trips():
    with connection() as con:
        rows = con.execute('SELECT payload FROM trips').fetchall()
    return sorted([json.loads(r[0]) for r in rows], key=lambda t: t['updated_at'], reverse=True)


@app.get('/api/v1/trips/{trip_id}')
def trip_detail(trip_id: str):
    return load(trip_id)


def delete_archives(trip_id=None):
    """Delete saved context atomically; keep unrelated trips even when revisions shared a conversation."""
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        trips = [json.loads(row[0]) for row in con.execute('SELECT payload FROM trips')]
        conversations = [json.loads(row[0]) for row in con.execute('SELECT payload FROM conversations')]
        if trip_id is None:
            counts = {table: con.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                      for table in ('trips', 'conversations', 'documents')}
            for table in ('navigation_runs', 'journal_photos', 'journals', 'trips', 'conversations', 'documents'):
                con.execute(f'DELETE FROM {table}')
            con.execute("INSERT OR REPLACE INTO app_state VALUES ('initialized', '1')")
            con.execute("INSERT OR REPLACE INTO app_state VALUES ('data_revision', ?)", (uid(),))
            return {'deleted': counts, 'all': True, 'conversation_ids': [c['id'] for c in conversations]}
        target = next((t for t in trips if t['id'] == trip_id), None)
        if target is None:
            raise HTTPException(404, '这段旅程不存在')
        related = {target.get('conversation_id'), target.get('review_conversation_id')} - {None, ''}
        related.update(c['id'] for c in conversations if c.get('source_trip_id') == trip_id
                       or (not c.get('source_trip_id') and c.get('owner_trip_id', c.get('trip_id')) == trip_id)
                       or (target.get('document_id') and c.get('source_document_id') == target['document_id']
                           and not (c.get('source_trip_id') or c.get('owner_trip_id') or c.get('trip_id'))))
        removed = [c for c in conversations if c['id'] in related]
        doc_ids = {target.get('document_id')} | {c.get('source_document_id') for c in removed}
        con.execute('DELETE FROM navigation_runs WHERE trip_id=?', (trip_id,))
        con.execute('DELETE FROM journal_photos WHERE trip_id=?', (trip_id,))
        con.execute('DELETE FROM journals WHERE trip_id=?', (trip_id,))
        con.execute('DELETE FROM trips WHERE id=?', (trip_id,))
        con.executemany('DELETE FROM conversations WHERE id=?', [(cid,) for cid in related])
        remaining = [t for t in trips if t['id'] != trip_id]
        for trip in remaining:
            changed = False
            for field in ('conversation_id', 'review_conversation_id'):
                if trip.get(field) in related:
                    trip.pop(field, None)
                    changed = True
            if trip.get('source_trip_id') == trip_id:
                trip.pop('source_trip_id', None)
                changed = True
            if changed:
                con.execute('UPDATE trips SET payload=? WHERE id=?', (json.dumps(trip, ensure_ascii=False), trip['id']))
        referenced_docs = {t.get('document_id') for t in remaining} | {
            c.get('source_document_id') for c in conversations if c['id'] not in related}
        orphan_docs = doc_ids - referenced_docs - {None, ''}
        con.executemany('DELETE FROM documents WHERE id=?', [(doc,) for doc in orphan_docs])
        con.execute("INSERT OR REPLACE INTO app_state VALUES ('initialized', '1')")
        return {'deleted': {'trips': 1, 'conversations': len(removed), 'documents': len(orphan_docs)},
                'all': False, 'trip_id': trip_id, 'conversation_ids': sorted(related), 'document_ids': sorted(orphan_docs)}


@app.delete('/api/v1/trips/{trip_id}')
def delete_trip(trip_id: str):
    return delete_archives(trip_id)


@app.delete('/api/v1/local-data')
def reset_local_data():
    return delete_archives()


@app.post('/api/v1/demo')
def create_demo():
    return save(sample_trip())


def save_conversation(conversation, require_existing=False):
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        if require_existing and not con.execute('SELECT 1 FROM conversations WHERE id=?', (conversation['id'],)).fetchone():
            raise HTTPException(409, '这段对话已清空，请开启新对话')
        for field, table in [('source_trip_id', 'trips'), ('source_document_id', 'documents')]:
            if conversation.get(field) and not con.execute(f'SELECT 1 FROM {table} WHERE id=?', (conversation[field],)).fetchone():
                raise HTTPException(409, '原攻略或存档已删除，请重新开始')
        con.execute('INSERT OR REPLACE INTO conversations VALUES (?,?)', (conversation['id'], json.dumps(conversation, ensure_ascii=False)))
    return conversation


def get_conversation(conversation_id):
    with connection() as con:
        row = con.execute('SELECT payload FROM conversations WHERE id=?', (conversation_id,)).fetchone()
    if not row:
        raise HTTPException(404, '这段对话不存在，可以重新开始')
    return json.loads(row[0])


@app.post('/api/v1/conversations')
def create_conversation():
    return save_conversation({'id': uid(), 'mode': chat.mode(), 'plan': None, 'trip_id': None, 'messages': [
        {'id': uid(), 'role': 'assistant', 'content': '你好，我是你的慢旅行搭子。\n想去哪座城市走走？告诉我你的时间和偏好，我们一起把想法变成一段旅程。', 'mode': chat.mode()}
    ]})


@app.get('/api/v1/conversations/{conversation_id}')
def conversation_detail(conversation_id: str):
    conversation = get_conversation(conversation_id)
    conversation['mode'] = chat.mode()
    if conversation.get('intake_version', 0) < 4 and len(conversation['messages']) == 1 and (conversation.get('source_trip_id') or conversation.get('source_document_id')):
        question = intake_question(conversation.get('profile', {}))
        content = '攻略已收到。可以先保留原文主线，按每天的地点分布整理一版可调整的安排；出行方式没定也没关系，我会帮你比较方案。' + question
        if conversation['messages'][0]['content'] != content:
            conversation['messages'][0]['content'] = content
            conversation['intake_version'] = 4
            save_conversation(conversation)
    return conversation


def document_source(document_id):
    with connection() as con:
        row = con.execute('SELECT filename, content FROM documents WHERE id=?', (document_id,)).fetchone()
    if not row:
        raise HTTPException(404, '这份攻略不存在，请重新上传')
    return {'filename': row[0], 'content': row[1], 'title': row[0], 'document_id': document_id}


def intake_question(profile):
    return '你现在最想让我先帮你解决哪件事？'


def routing_question(profile, issues):
    name = re.split('[：:]', issues.splitlines()[0])[0].strip()[:80] if issues else ''
    if '起点' in name:
        return '这一天具体准备从哪里出发？'
    return f'关于「{name}」，你最想在这里体验什么？' if name else intake_question(profile)


@app.post('/api/v1/documents/{document_id}/conversation')
async def conversation_from_document(document_id: str):
    source = document_source(document_id)
    with connection() as con:
        conversations = [json.loads(row[0]) for row in con.execute('SELECT payload FROM conversations')]
    existing = next((c for c in conversations if c.get('source_document_id') == document_id), None)
    if existing:
        return conversation_detail(existing['id'])
    profile = chat.TravelProfile().model_dump()
    conversation = {'id': uid(), 'mode': chat.mode(), 'plan': None, 'trip_id': None,
        'source_document_id': document_id, 'filename': source['filename'], 'profile': profile, 'intake_version': 4,
        'review_ready': False, 'review_changes': [], 'messages': [{'id': uid(), 'role': 'assistant', 'mode': chat.mode(),
            'content': f'已收到《{source["filename"]}》。未配置模型时暂不能分析具体攻略；配置后我可以先整理一版暂定方案，再根据你的反馈调整。' + intake_question(profile)}]}
    if chat.mode() == 'live':
        try:
            result, mode = await chat.reply([{'role': 'user', 'content': '这是刚上传的攻略。请先评估整份行程能否转为路线，给出有依据的初步建议并说明暂定条件。缺少关键出行信息时只问一个最重要的问题；如果交通方式未定，给出可选建议而不是要求游客懂当地路线，用户委托你推荐时先给方案，不机械重复追问。'}], None, {
                'original_guide': source['content'], 'filename': source['filename'], 'known_profile': profile,
                'initial_upload': True})
            conversation.update(mode=mode, plan=result.plan.model_dump() if result.plan else None,
                review_ready=bool(result.review_ready and result.plan), review_changes=result.review_changes,
                assumptions=result.assumptions)
            # The uploaded author's choices are not the traveller's confirmed preferences.
            conversation['messages'][0]['content'] = chat.one_question_reply(result.reply)
        except Exception:
            conversation['messages'][0]['content'] = '攻略已保存，但 AI 这次暂时没有回复。你可以直接说说想解决的问题后重试，不需要重新上传。'
    return save_conversation(conversation)


class ReviewRequest(BaseModel):
    for_routing: bool = False
    questions: str = Field(default='', max_length=3000)


@app.post('/api/v1/trips/{trip_id}/review')
def begin_review(trip_id: str, body: ReviewRequest | None = None):
    trip = load(trip_id)
    existing = trip.get('review_conversation_id') or trip.get('conversation_id')
    if existing:
        conversation = get_conversation(existing)
        owner = conversation.get('source_trip_id') or conversation.get('owner_trip_id') or conversation.get('trip_id')
        if owner and owner != trip_id:
            conversation = deepcopy(conversation)
            conversation.update(id=uid(), source_trip_id=trip_id, owner_trip_id=trip_id, trip_id=None)
            save_conversation(conversation)
            trip.update(conversation_id=conversation['id'], review_conversation_id=conversation['id'])
            save(trip, require_existing=True)
        elif not conversation.get('source_trip_id'):
            conversation.update(source_trip_id=trip_id, owner_trip_id=trip_id, trip_id=None,
                                profile=conversation.get('profile') or trip.get('travel_profile') or chat.TravelProfile().model_dump())
            save_conversation(conversation, require_existing=True)
            trip['review_conversation_id'] = conversation['id']
            save(trip, require_existing=True)
        existing = conversation['id']
        if body and body.for_routing:
            profile = {**conversation.get('profile', {}), **(trip.get('travel_profile') or {})}
            question = '已确认的景点会保留。' + routing_question(profile, body.questions)
            if conversation['messages'][-1]['content'] != question:
                conversation['messages'].append({'id': uid(), 'role': 'assistant', 'mode': chat.mode(), 'content': question})
            conversation.update(profile=profile, source_trip_id=trip_id, review_ready=False, trip_id=None, routing_issues=body.questions)
            return save_conversation(conversation, require_existing=True)
        return conversation_detail(existing)
    days = trip.get('days') or [dict(trip, day_number=1, summary='')]
    plan = {'title': trip['title'], 'city': trip['city'], 'days': [
        {'day_number': day['day_number'], 'title': day['title'], 'city': day['city'], 'summary': day.get('summary', ''),
         'stops': [{'name': s['name'], 'duration_minutes': s['duration_minutes'], 'period': s['period'],
                    'order_locked': s['order_locked'], 'tasks': [t['description'] for t in s['tasks']]}
                   for s in stops_on_day(trip, day['day_number'])]}
        for day in days if stops_on_day(trip, day['day_number'])]}
    if not plan['days']:
        raise HTTPException(409, '这份攻略还没有识别出地点，请先通过 AI 旅伴整理旅行需求')
    plan = chat.PlanSuggestion.model_validate(plan).model_dump()
    profile = trip.get('travel_profile') or chat.TravelProfile().model_dump()
    conversation = {'id': uid(), 'mode': chat.mode(), 'plan': plan, 'trip_id': None, 'source_trip_id': trip_id,
        'profile': profile, 'review_ready': False, 'review_changes': [], 'intake_version': 4,
        'messages': [{'id': uid(), 'role': 'assistant', 'mode': chat.mode(), 'content':
            f'已带入《{trip["title"]}》，已确认的景点会保留。我会先根据现有安排提出可调整的建议，不需要你先决定所有细节。' + routing_question(profile, body.questions if body else '')}]}
    save_conversation(conversation)
    trip['review_conversation_id'] = conversation['id']
    save(trip, require_existing=True)
    return conversation


class RoutingReviewRequest(BaseModel):
    day_number: int = Field(default=1, ge=1, le=30)
    questions: str = Field(min_length=1, max_length=3000)


@app.post('/api/v1/trips/{trip_id}/routing-review')
async def routing_review(trip_id: str, body: RoutingReviewRequest):
    trip = load(trip_id)
    get_day(trip, body.day_number)
    existing_review = bool(trip.get('review_conversation_id'))
    conversation = begin_review(trip_id)
    conversation.update(source_trip_id=trip_id, routing_issues=body.questions,
                        routing_day=body.day_number, review_ready=False, trip_id=None)
    day = get_day(trip, body.day_number)
    map_status = [{'name':stop['name'], 'located':bool(stop.get('place')),
                   'map_place':(stop.get('place') or {}).get('name', '')} for stop in stops_on_day(trip, body.day_number)]
    prompt = ('第%d天路线核查发现：%s。请结合原攻略和已知偏好，先说明已做的核查，'
              '只根据地图状态确认哪些点已定位；located=false 仅表示当前没有保存位置，不代表曾经搜索、搜索失败或地图没有结果。状态未知时不能声称全部已定位或已实测距离。'
              '这一步不会修改攻略或路线，不要声称已修改地点、顺序、任务或停留时长。'
              '只问一个真正需要旅行者回答的问题；能由地图工具判断的入口不要让游客选择。'
              '如果是网络、权限或供应商服务错误，明确说明需要重试，不要询问无关偏好。'
              '暂未完成真实道路规划，不要声称完整路线已经生成。' % (body.day_number, body.questions))
    try:
        result, mode = await chat.reply([{'role':'user', 'content':prompt}], conversation.get('plan'),
            {'original_guide':trip.get('content', ''), 'known_profile':conversation.get('profile', {}),
             'routing_issues':body.questions, 'day_number':body.day_number,
             'actual_map_status':map_status, 'origin_located':bool(day['origin'].get('place')),
             'route_complete':bool((day.get('route') or {}).get('complete'))})
        reply = chat.one_question_reply(result.reply)
    except Exception:
        mode = chat.mode()
        reply = ('AI 暂时无法生成追问。当前问题：' + body.questions +
                 (' 你准备从哪里出发？也可以告诉我你想从第一站开始。' if '起点' in body.questions else ' 你可以补充相关信息，稍后再试。'))
    message = {'id':uid(), 'role':'assistant', 'mode':mode, 'content':reply}
    if not existing_review and len(conversation['messages']) == 1:
        conversation['messages'][0] = message
    else:
        conversation['messages'].append(message)
    return save_conversation(conversation, require_existing=True)


class ChatMessage(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@app.post('/api/v1/conversations/{conversation_id}/messages')
async def converse(conversation_id: str, body: ChatMessage):
    conversation = get_conversation(conversation_id)
    if not body.content.strip():
        raise HTTPException(422, '先写下想去哪里，或者想怎样旅行吧')
    if len(conversation['messages']) >= 41:
        raise HTTPException(422, '这段对话已聊了很多，请开启新对话继续规划')
    message = {'id': uid(), 'role': 'user', 'content': body.content.strip()}
    messages = conversation['messages'] + [message]
    try:
        if conversation.get('source_trip_id'):
            original = load(conversation['source_trip_id'])
            result, mode = await chat.reply(messages, conversation['plan'], {
                'original_guide': original['content'], 'filename': original['filename'],
                'known_profile': conversation.get('profile', {}), 'original_title': original['title'],
                'routing_issues': conversation.get('routing_issues', '')})
        elif conversation.get('source_document_id'):
            original = document_source(conversation['source_document_id'])
            result, mode = await chat.reply(messages, conversation['plan'], {
                'original_guide': original['content'], 'filename': original['filename'],
                'known_profile': conversation.get('profile', {}), 'original_title': original['title'],
                'routing_issues': conversation.get('routing_issues', '')})
        else:
            result, mode = await chat.reply(messages, conversation['plan'])
    except Exception:
        # Upstream errors may carry request headers; never expose the raw error.
        raise HTTPException(502, '旅伴暂时没有回复，请重试；也可以检查后端模型配置。你的原有草案仍保留。')
    conversation['messages'] = messages + [{'id': uid(), 'role': 'assistant', 'content': chat.one_question_reply(result.reply), 'mode': mode}]
    conversation['mode'] = mode
    if result.assumptions or result.plan:
        conversation['assumptions'] = result.assumptions
    # Null means there is no current usable plan; never allow an older plan to
    # masquerade as the answer to a new city or an unsupported request.
    if conversation.get('source_trip_id') or conversation.get('source_document_id'):
        profile = dict(conversation.get('profile', {}))
        if result.profile:
            profile.update({key: value for key, value in result.profile.model_dump(exclude_unset=True).items() if value is not None and value != ''})
        conversation['profile'] = chat.TravelProfile.model_validate(profile).model_dump()
        conversation['review_ready'] = bool(result.review_ready and result.plan)
        conversation['review_changes'] = result.review_changes
        if result.plan:
            conversation['plan'] = result.plan.model_dump()
    else:
        conversation['plan'] = result.plan.model_dump() if result.plan else None
        if result.profile:
            profile = dict(conversation.get('profile', {}))
            profile.update({key: value for key, value in result.profile.model_dump(exclude_unset=True).items() if value is not None and value != ''})
            conversation['profile'] = chat.TravelProfile.model_validate(profile).model_dump()
    conversation['trip_id'] = None
    return save_conversation(conversation, require_existing=True)


@app.post('/api/v1/conversations/{conversation_id}/trip')
def conversation_trip(conversation_id: str):
    conversation = get_conversation(conversation_id)
    if conversation['trip_id']:
        return load(conversation['trip_id'])
    if not conversation['plan']:
        raise HTTPException(409, '先和旅伴聊出一份行程草案，再开始核对地点')
    if (conversation.get('source_trip_id') or conversation.get('source_document_id')) and not conversation.get('review_ready'):
        raise HTTPException(409, '还没有可采用的完整草案，请让 AI 根据现有信息先给出暂定方案')
    plan = chat.PlanSuggestion.model_validate(conversation['plan'])
    transcript = '\n\n'.join(('我：' if m['role'] == 'user' else '旅伴：') + m['content'] for m in conversation['messages'])
    stops, days = [], []
    proposed_days = [d.model_dump() for d in plan.days] if plan.days else [{'day_number': 1, 'title': plan.title, 'city': plan.city, 'summary': '', 'stops': [s.model_dump() for s in plan.stops]}]
    for proposed_day in proposed_days:
        number = proposed_day['day_number']
        days.append({'day_number': number, 'title': proposed_day['title'], 'city': proposed_day['city'], 'summary': proposed_day['summary'], 'status': 'draft', 'mode': 'original', 'route': None, 'origin': {'name': '待设置起点', 'x': 77, 'y': 12}})
        for i, proposed in enumerate(proposed_day['stops']):
            stop = new_stop(proposed['name'], i, '对话生成的建议：' + proposed['name'] + '；尚未进行地图核验。')
            stop.update(day_number=number, duration_minutes=proposed['duration_minutes'],
                period=proposed.get('period'), order_locked=proposed.get('order_locked', False), confirmed=True)
            stop['tasks'] = [{'id': uid(), 'description': text, 'completed': False} for text in proposed['tasks']]
            stops.append(stop)
    trip = make_trip(plan.title, stops, transcript, 'AI 旅伴对话', plan.city)
    trip.update(days=days, conversation_id=conversation_id)
    trip['assumptions'] = conversation.get('assumptions', [])
    if conversation.get('profile'):
        trip['travel_profile'] = conversation['profile']
    if conversation.get('source_trip_id'):
        original = load(conversation['source_trip_id'])
        trip.update(content=original['content'], filename=original['filename'], document_id=original.get('document_id'),
            source_trip_id=original['id'], travel_profile=conversation['profile'], review_changes=conversation.get('review_changes', []),
            review_conversation_id=conversation_id, planner_mode='llm' if conversation['mode'] == 'live' else 'offline',
            review_transcript=transcript)
        # Preserve per-day starting points unless the traveller changed the starting preference.
        old_profile = original.get('travel_profile') or {}
        new_profile = conversation.get('profile') or {}
        same_start = all((old_profile.get(k) or None) == (new_profile.get(k) or None) for k in ('start_location', 'start_from_first_stop'))
        if same_start:
            for day in trip['days']:
                old_day = next((d for d in original.get('days', []) if d['day_number'] == day['day_number']), None)
                if old_day:
                    day['origin'] = dict(old_day['origin'])
        # A new draft keeps a traveller's confirmation of unchanged destinations.
        for stop in trip['stops']:
            matches = [s for s in original['stops'] if s['name'] == stop['name'] and s.get('day_number', 1) == stop['day_number']]
            if len(matches) == 1:
                old = matches[0]
                for key in ('place', 'address', 'navigation_mode', 'navigation_reason', 'navigation_manual', 'navigation_evidence'):
                    if key in old:
                        stop[key] = old[key]
    elif conversation.get('source_document_id'):
        original = document_source(conversation['source_document_id'])
        trip.update(content=original['content'], filename=original['filename'], document_id=conversation['source_document_id'],
            travel_profile=conversation['profile'], review_changes=conversation.get('review_changes', []),
            review_conversation_id=conversation_id, planner_mode='llm' if conversation['mode'] == 'live' else 'offline', review_transcript=transcript)
    trip['origin']['name'] = '待设置起点'
    trip['parse_notice'] = '已采用你确认的行程草案；导航点将自动匹配，地点与安排可随时修改，多日进度分别保存。'
    save(trip)
    if conversation.get('source_trip_id') or conversation.get('owner_trip_id'):
        # A revised draft is a separate archive: copy the context instead of sharing
        # a mutable conversation with the original trip.
        branch = deepcopy(conversation)
        branch.update(id=uid(), source_trip_id=trip['id'], owner_trip_id=trip['id'], trip_id=None)
        save_conversation(branch)
        trip.update(conversation_id=branch['id'], review_conversation_id=branch['id'])
        save(trip, require_existing=True)
    else:
        conversation['owner_trip_id'] = trip['id']
    conversation['trip_id'] = trip['id']
    save_conversation(conversation, require_existing=True)
    return trip


@app.post('/api/v1/documents')
async def document(file: UploadFile):
    with connection() as con:
        row = con.execute("SELECT value FROM app_state WHERE key='data_revision'").fetchone()
        revision = row[0] if row else '0'
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, '文件超过 10 MB，请裁剪后再试')
    if not data:
        raise HTTPException(422, '文件是空的，换一份攻略试试')
    ext = Path(file.filename or '').suffix.lower()
    if ext not in {'.txt', '.md', '.pdf', '.docx'}:
        raise HTTPException(422, '请选择 TXT、Markdown、DOCX 或文本型 PDF 文件')
    try:
        if ext == '.docx':
            text = extract_docx(data)
        elif ext == '.pdf':
            if not data.startswith(b'%PDF-'):
                raise ValueError()
            text = '\n'.join(f'\n[第 {i+1} 页]\n{p.extract_text() or ""}' for i, p in enumerate(PdfReader(BytesIO(data)).pages))
            if not re.sub(r'\[第 \d+ 页\]', '', text).strip():
                raise HTTPException(422, '没有可提取的文字，暂不支持扫描 PDF')
        else:
            try:
                text = data.decode('utf-8-sig')
            except UnicodeDecodeError:
                text = data.decode('gb18030')
            if '\x00' in text:
                raise ValueError()
    except HTTPException:
        raise
    except ExpandedDocumentTooLarge:
        raise HTTPException(413, 'Word 文档展开后的内容过大，请裁剪后再试')
    except Exception:
        raise HTTPException(422, 'Word 文件无法读取，请使用未加密、未损坏的 .docx 文件；不支持旧版 .doc' if ext == '.docx' else '文件无法读取，请检查是否为有效的文本文件或 PDF')
    if not text.strip():
        raise HTTPException(422, '未提取到文本，换一份攻略试试')
    if len(text) > 30000:
        raise HTTPException(413, '文本超过 30,000 字符，请裁剪后再试')
    doc_id = uid()
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        row = con.execute("SELECT value FROM app_state WHERE key='data_revision'").fetchone()
        if (row[0] if row else '0') != revision:
            raise HTTPException(409, '上传期间测试数据已重置，请重新上传')
        con.execute('INSERT INTO documents VALUES (?,?,?)', (doc_id, file.filename, text))
    return {'document_id': doc_id, 'filename': file.filename, 'characters': len(text)}


class CreateTrip(BaseModel):
    document_id: str
    requested_days: int | None = Field(default=None, ge=1, le=30)


@app.post('/api/v1/trips')
async def parse_guide(body: CreateTrip):
    with connection() as con:
        doc = con.execute('SELECT filename, content FROM documents WHERE id=?', (body.document_id,)).fetchone()
    if not doc:
        raise HTTPException(404, '攻略文件不存在')
    filename, text = doc
    try:
        proposal, planner_mode = await guide_planner.plan_guide(text, filename, body.requested_days)
    except Exception:
        raise HTTPException(502, '模型暂时未能生成有效的多日计划，请重试。原攻略已保留，无需重新上传。')
    if len(proposal['days']) > 30:
        raise HTTPException(422, '当前一次最多支持30天，原攻略仍保留，请减少单次规划范围')
    stops, days = [], []
    for proposed_day in proposal['days']:
        number = proposed_day['day_number']
        days.append({'day_number': number, 'title': proposed_day['title'], 'city': proposed_day['city'],
            'summary': proposed_day['summary'], 'status': 'draft', 'mode': 'original', 'route': None,
            'origin': {'name': '待设置起点', 'x': 77, 'y': 12}})
        for index, proposed_stop in enumerate(proposed_day['stops']):
            stop = new_stop(proposed_stop['name'], index, proposed_stop['source_excerpt'])
            stop.update(day_number=number, duration_minutes=proposed_stop['duration_minutes'],
                period=proposed_stop['period'], order_locked=proposed_stop['order_locked'])
            stop['tasks'] = [{'id': uid(), 'description': t, 'completed': False} for t in proposed_stop['tasks']]
            stops.append(stop)
    trip = make_trip(proposal['title'], stops, text, filename, proposal['city'])
    trip.update(document_id=body.document_id, days=days, planner_mode=planner_mode, warnings=proposal.get('warnings', []))
    trip['parse_notice'] = ('AI 已根据整份攻略安排每天的地点、预计逗留时长、建议时段与顺序，你只需确认地点是否正确。' if planner_mode == 'llm'
        else '未配置模型：已按原文分天标题和列表自动分组；这不是 LLM 规划。配置模型后可重新导入并自动理解完整攻略。')
    return save(trip)


class BaiduPlace(BaseModel):
    provider: Literal['baidu'] = 'baidu'
    uid: str = Field(default='', max_length=150)
    name: str = Field(min_length=1, max_length=200)
    address: str = Field(default='', max_length=500)
    city: str = Field(min_length=1, max_length=100)
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    coord_type: Literal['BD09LL'] = 'BD09LL'


class StopEdit(BaseModel):
    place: BaiduPlace | None = None
    day_number: int = Field(default=1, ge=1, le=30)
    name: str = Field(min_length=1, max_length=80)
    address: str = Field(default='', max_length=200)
    confirmed: bool = False
    duration_minutes: int = Field(default=40, gt=0, le=1440)
    order_locked: bool = False
    period: Literal['morning', 'noon', 'afternoon', 'evening'] | None = None
    navigation_reason: str = Field(default='', max_length=1000)
    navigation_mode: str = Field(default='', max_length=30)
    navigation_manual: bool = False


class NavigationRequest(BaseModel):
    day_number: int = Field(default=1, ge=1, le=30)
    stop_id: str | None = None
    origin_name: str = Field(default='', max_length=200)
    destination_name: str = Field(default='', max_length=200)
    candidates: list[BaiduPlace] = Field(default_factory=list, max_length=24)
    route_transport: Literal['walking', 'driving', 'cycling', 'mixed', 'taxi'] | None = None
    failed_queries: list[str] = Field(default_factory=list, max_length=6)
    search_city: str = Field(default='', max_length=80)
    search_reason: str = Field(default='', max_length=600)


def navigation_context(trip, body):
    day = get_day(trip, body.day_number)
    stops = stops_on_day(trip, body.day_number)
    stop = next((s for s in stops if s['id'] == body.stop_id), None)
    if body.stop_id and not stop:
        raise HTTPException(404, '当天没有这个地点')
    name = (body.destination_name or (stop['name'] if stop else body.origin_name)).strip()
    if not name or name == '待设置起点':
        raise HTTPException(422, '请告诉我当天从哪家酒店或哪个具体地点出发，不需要自己判断导航入口')
    profile = dict(trip.get('travel_profile') or {})
    if not profile.get('transport') and body.route_transport:
        profile['transport'] = body.route_transport  # proposal for this calculation, not a saved user preference
    if not profile.get('transport'):
        raise HTTPException(409, '请先通过「和 AI 完善攻略」补充出行方式，再自动推荐导航点')
    return name, day['city'], profile, stops


def navigation_guide_context(trip, body):
    day = get_day(trip, body.day_number)
    stops = stops_on_day(trip, body.day_number)
    stop = next((s for s in stops if s['id'] == body.stop_id), {})
    return {'day_number': body.day_number, 'day_title': day.get('title', ''),
            'day_summary': day.get('summary', ''), 'source_excerpt': stop.get('source_excerpt', ''),
            'stop_address': stop.get('address', ''),
            'neighboring_stops': [s['name'] for s in stops], 'original_guide': trip.get('content', '')[:10000],
            'traveler_clarifications': trip.get('review_transcript', '')[-8000:]}


@app.post('/api/v1/trips/{trip_id}/navigation/queries')
async def navigation_queries(trip_id: str, body: NavigationRequest):
    trip = load(trip_id)
    name, city, profile, _ = navigation_context(trip, body)
    try:
        return await navigation.plan_search(name, city, profile, navigation_guide_context(trip, body),
            not body.stop_id and not body.destination_name, body.failed_queries, [p.model_dump() for p in body.candidates])
    except Exception:
        raise HTTPException(502, 'AI 地点与地区分析暂时失败，已保留原地点，请稍后重试')


@app.post('/api/v1/trips/{trip_id}/navigation/recommend')
async def recommend_navigation(trip_id: str, body: NavigationRequest):
    trip = load(trip_id)
    name, city, profile, stops = navigation_context(trip, body)
    context = navigation_guide_context(trip, body)
    if body.search_city:
        if not navigation.valid_search_region(city, body.search_city, context):
            raise HTTPException(409, '检索地区与当天攻略不一致，请重新分析地点')
        city = body.search_city
    context['search_reason'] = body.search_reason
    try:
        return await navigation.choose(name, city, profile, [p.model_dump() for p in body.candidates],
            [s['name'] for s in stops], not body.stop_id and not body.destination_name, context)
    except Exception:
        raise HTTPException(502, 'AI 导航点推荐暂时失败，未采用任意候选或改动原有位置，请重试')


class MapToolResult(BaseModel):
    call_id: str = Field(min_length=1, max_length=200)
    places: list[BaiduPlace] = Field(default_factory=list, max_length=8)
    error: str = Field(default='', max_length=300)


def read_map_run(trip_id, run_id):
    with connection() as con:
        row = con.execute('SELECT payload, revision, created_at FROM navigation_runs WHERE id=? AND trip_id=?', (run_id, trip_id)).fetchone()
    if not row or datetime.now(timezone.utc).timestamp()-row[2] > 900:
        raise HTTPException(409, '这次地图核查已失效，请重新规划')
    state = json.loads(row[0])
    if load(trip_id)['updated_at'] != state['trip_version']:
        raise HTTPException(409, '行程已修改，旧地图核查结果不再采用')
    return state, row[1]


def store_map_run(trip_id, state, expected_revision=None):
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        trip = con.execute('SELECT payload FROM trips WHERE id=?', (trip_id,)).fetchone()
        if not trip or json.loads(trip[0])['updated_at'] != state['trip_version']:
            raise HTTPException(409, '行程已删除、重置或修改，未保存旧地图核查')
        if expected_revision is None:
            cutoff = datetime.now(timezone.utc).timestamp()-900
            con.execute('DELETE FROM navigation_runs WHERE created_at<?', (cutoff,))
            con.execute('INSERT INTO navigation_runs VALUES (?,?,?,?,?)', (state['id'], trip_id,
                json.dumps(state, ensure_ascii=False), 0, datetime.now(timezone.utc).timestamp()))
        else:
            cursor = con.execute('UPDATE navigation_runs SET payload=?, revision=revision+1 WHERE id=? AND trip_id=? AND revision=?',
                (json.dumps(state, ensure_ascii=False), state['id'], trip_id, expected_revision))
            if cursor.rowcount != 1:
                raise HTTPException(409, '地图工具结果已提交或失效，请重新规划')


@app.post('/api/v1/trips/{trip_id}/navigation/agent')
async def begin_map_agent(trip_id: str, body: NavigationRequest):
    trip = load(trip_id)
    require_editable(trip, body.day_number)
    name, city, profile, stops = navigation_context(trip, body)
    context = navigation_guide_context(trip, body)
    anchors = [s['place'] for s in stops if s.get('place')]
    origin = get_day(trip, body.day_number)['origin'].get('place')
    if origin:
        anchors.insert(0, origin)
    state = map_agent.new_run(uid(), name, city, profile, context,
        not body.stop_id and not body.destination_name, anchors)
    state.update(trip_version=trip['updated_at'], stop_id=body.stop_id, day_number=body.day_number)
    try:
        result = await map_agent.advance(state)
    except Exception:
        raise HTTPException(502, 'AI 地图工具调用暂时失败，请确认模型支持工具调用后重试；原地点已保留')
    store_map_run(trip_id, state)
    return result


@app.post('/api/v1/trips/{trip_id}/navigation/agent/{run_id}/result')
async def continue_map_agent(trip_id: str, run_id: str, body: MapToolResult):
    state, revision = read_map_run(trip_id, run_id)
    try:
        map_agent.accept_map_result(state, body.call_id, [p.model_dump() for p in body.places], body.error)
    except ValueError:
        raise HTTPException(409, '地图工具调用编号不匹配或已提交，请重新规划')
    try:
        result = await map_agent.advance(state)
    except Exception:
        raise HTTPException(502, 'AI 读取地图工具结果暂时失败，未改变地点，请重试')
    store_map_run(trip_id, state, revision)
    return result


class ResolvedStop(BaseModel):
    verification_run_id: str | None = Field(default=None, max_length=50)
    stop_id: str
    source_name: str
    place: BaiduPlace
    reason: str = Field(default='', max_length=1000)


class ResolvedNavigation(BaseModel):
    day_number: int = Field(default=1, ge=1, le=30)
    transport: str
    expected_updated_at: str
    stops: list[ResolvedStop] = Field(default_factory=list, max_length=8)
    origin: BaiduPlace | None = None
    origin_verification_run_id: str | None = Field(default=None, max_length=50)


@app.post('/api/v1/trips/{trip_id}/navigation/resolve')
def save_resolved_navigation(trip_id: str, body: ResolvedNavigation):
    trip = load(trip_id)
    require_editable(trip, body.day_number)
    actual_transport = (trip.get('travel_profile') or {}).get('transport')
    if trip['updated_at'] != body.expected_updated_at or (actual_transport and actual_transport != body.transport):
        raise HTTPException(409, '行程或出行偏好已变化，请刷新后重新规划')
    stops = {s['id']: s for s in stops_on_day(trip, body.day_number)}
    if len({s.stop_id for s in body.stops}) != len(body.stops):
        raise HTTPException(422, '重复的导航点')
    for resolved in body.stops:
        stop = stops.get(resolved.stop_id)
        if not stop or stop['name'] != resolved.source_name or not stop['confirmed']:
            raise HTTPException(409, '景点已变化或尚未确认，请刷新后重试')
        if stop.get('navigation_manual'):
            raise HTTPException(409, '该导航点已由你手动修改，系统不会覆盖')
        if resolved.verification_run_id:
            run, _ = read_map_run(trip_id, resolved.verification_run_id)
            checked = (run.get('result') or {}).get('place')
            if run.get('stop_id') != resolved.stop_id or run['day_number'] != body.day_number or checked != resolved.place.model_dump():
                raise HTTPException(409, '导航点与地图工具核查记录不一致，未采用该位置')

    for resolved in body.stops:
        stops[resolved.stop_id].update(place=resolved.place.model_dump(), navigation_mode=body.transport,
            navigation_reason=resolved.reason, navigation_manual=False, address=resolved.place.address)
        if resolved.verification_run_id:
            run, _ = read_map_run(trip_id, resolved.verification_run_id)
            stops[resolved.stop_id]['navigation_evidence'] = {**run['result']['evidence'], 'run_id': resolved.verification_run_id, 'trace': run['trace']}
    if body.origin:
        if body.origin_verification_run_id:
            origin_run, _ = read_map_run(trip_id, body.origin_verification_run_id)
            if origin_run.get('stop_id') is not None or origin_run['day_number'] != body.day_number or (origin_run.get('result') or {}).get('place') != body.origin.model_dump():
                raise HTTPException(409, '起点与地图工具核查记录不一致')
        get_day(trip, body.day_number)['origin'].update(name=body.origin.name, place=body.origin.model_dump())
    if body.stops or body.origin:
        invalidate_day(trip, body.day_number)
        return save(trip, require_existing=True, expected_updated_at=body.expected_updated_at)
    return trip


@app.post('/api/v1/trips/{trip_id}/stops')
async def add_stop(trip_id: str, body: StopEdit):
    trip = load(trip_id)
    require_editable(trip, body.day_number)
    if len(stops_on_day(trip, body.day_number)) >= 8:
        raise HTTPException(422, '当天最多8站，请调整到其他日期')
    index = max((s['original_order'] for s in stops_on_day(trip, body.day_number)), default=-1) + 1
    stop = new_stop(body.name, index)
    stop.update(body.model_dump())
    try:
        stop.update(await guide_planner.plan_added_stop(body.name, get_day(trip, body.day_number), stops_on_day(trip, body.day_number)))
    except Exception:
        raise HTTPException(502, 'AI 暂时未能安排这个地点的逗留时长，请重试；原有行程已保留。')
    trip['stops'].append(stop)
    invalidate_day(trip, body.day_number)
    return save(trip, require_existing=True)


@app.patch('/api/v1/trips/{trip_id}/stops/{stop_id}')
async def edit_stop(trip_id: str, stop_id: str, body: StopEdit):
    trip = load(trip_id)
    stop = next((s for s in trip['stops'] if s['id'] == stop_id), None)
    if not stop:
        raise HTTPException(404, '地点不存在')
    number = stop.get('day_number', 1)
    require_editable(trip, number)
    updates = body.model_dump(exclude={'day_number'}, exclude_unset=True)
    name_changed = body.name != stop['name']
    address_changed = 'address' in updates and updates['address'] != stop.get('address', '')
    if (name_changed or address_changed) and 'place' not in updates:
        updates.update(place=None, navigation_manual=False, navigation_mode='', navigation_reason='')
    if name_changed:
        try:
            updates.update(await guide_planner.plan_added_stop(body.name, get_day(trip, number),
                [other for other in stops_on_day(trip, number) if other['id'] != stop_id]))
        except Exception:
            raise HTTPException(502, 'AI 暂时未能安排这个地点的逗留时长，请重试；原有行程已保留。')
    def location_key(place):
        return (place['uid'], place['lng'], place['lat']) if place else None

    place_changed = 'place' in updates and location_key(updates['place']) != location_key(stop.get('place'))
    confirmed_changed = updates.get('confirmed', stop['confirmed']) != stop['confirmed']
    old_route = get_day(trip, number).get('route') or {}
    demo_order_changed = old_route.get('provider') == 'demo' and any(
        key in updates and updates[key] != stop.get(key) for key in ('period', 'order_locked')
    )
    if name_changed or address_changed or place_changed:
        stop.pop('navigation_evidence', None)
    stop.update(updates)
    if name_changed or address_changed or place_changed or confirmed_changed or demo_order_changed:
        invalidate_day(trip, number)
    return save(trip, require_existing=True, expected_updated_at=trip['updated_at'])


@app.delete('/api/v1/trips/{trip_id}/stops/{stop_id}')
def delete_stop(trip_id: str, stop_id: str):
    trip = load(trip_id)
    stop = next((s for s in trip['stops'] if s['id'] == stop_id), None)
    if not stop:
        raise HTTPException(404, '地点不存在')
    number = stop.get('day_number', 1)
    require_editable(trip, number)
    trip['stops'] = [s for s in trip['stops'] if s['id'] != stop_id]
    for i, stop in enumerate(stops_on_day(trip, number)):
        stop['original_order'] = stop['plan_order'] = i
    invalidate_day(trip, number)
    return save(trip, require_existing=True)


class Origin(BaseModel):
    place: BaiduPlace | None = None
    day_number: int = Field(default=1, ge=1, le=30)
    name: str = Field(min_length=1, max_length=80)


class RouteTransport(BaseModel):
    transport: Literal['walking', 'driving', 'cycling']


@app.put('/api/v1/trips/{trip_id}/route-transport')
def set_route_transport(trip_id: str, body: RouteTransport):
    trip = load(trip_id)
    previous = (trip.get('travel_profile') or {}).get('transport')
    if previous == body.transport:
        return trip
    days = trip.get('days') or [dict(trip, day_number=1)]
    for day in days:
        require_editable(trip, day['day_number'])
    trip['travel_profile'] = {**(trip.get('travel_profile') or {}), 'transport': body.transport}
    for day in days:
        invalidate_day(trip, day['day_number'])
    return save(trip, require_existing=True)


@app.put('/api/v1/trips/{trip_id}/origin')
def set_origin(trip_id: str, body: Origin):
    trip = load(trip_id)
    require_editable(trip, body.day_number)
    origin = get_day(trip, body.day_number)['origin']
    place = body.place.model_dump() if body.place else None
    if origin['name'] == body.name and origin.get('place') == place:
        return trip
    origin.update(name=body.name, place=place)
    invalidate_day(trip, body.day_number)
    return save(trip, require_existing=True, expected_updated_at=trip['updated_at'])


class Plan(BaseModel):
    day_number: int = Field(default=1, ge=1, le=30)
    mode: Literal['original', 'optimized'] = 'original'


@app.post('/api/v1/trips/{trip_id}/plan')
def plan(trip_id: str, body: Plan):
    trip = load(trip_id)
    require_editable(trip, body.day_number)
    day = get_day(trip, body.day_number)
    stops = stops_on_day(trip, body.day_number)
    if day['origin'].get('place') or any(s.get('place') for s in stops):
        raise HTTPException(409, '这是模拟算路接口，不能替代真实地图路线。请刷新页面后生成道路路线；原有数据已保留。')
    if not 1 <= len(stops) <= 8:
        raise HTTPException(422, '请为当天添加1–8个景点后再规划')
    if not all(s['confirmed'] for s in stops):
        raise HTTPException(409, '请先逐一确认当天的所有地点')
    original = sorted(stops, key=lambda s: s['original_order'])
    ordered = optimize_order(original, day['origin']) if body.mode == 'optimized' else original
    distance = 0
    prev = day['origin']
    for i, stop in enumerate(ordered):
        stop['plan_order'] = i
        distance += math.hypot(stop['x'] - prev['x'], stop['y'] - prev['y']) * 35
        prev = stop
    trip['stops'] = sorted(trip['stops'], key=lambda s: (s.get('day_number', 1), s['plan_order']))
    day.update(status='planned', mode=body.mode, route={'provider': 'demo', 'distance_m': round(distance), 'duration_minutes': round(distance / 65), 'warning': '当天示意路线，非真实步行距离；跨城交通需另行核验'})
    sync_status(trip)
    return save(trip, require_existing=True)


class RoutePoint(BaseModel):
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)


class RouteStep(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    distance_m: float = Field(ge=0, allow_inf_nan=False)
    position: RoutePoint | None = None


class BrowserRouteLeg(BaseModel):
    transport: Literal['walking', 'driving', 'cycling'] | None = None
    intent: str = Field(default='', max_length=50)
    selection_reason: str = Field(default='', max_length=300)
    from_uid: str
    to_uid: str
    stop_id: str
    distance_m: float = Field(ge=0, allow_inf_nan=False)
    duration_s: float = Field(ge=0, allow_inf_nan=False)
    polyline: list[RoutePoint] = Field(min_length=1, max_length=50000)
    steps: list[RouteStep] = Field(default_factory=list, max_length=1000)

    @model_validator(mode='after')
    def require_visible_geometry(self):
        if self.distance_m > 0 and (len(self.polyline) < 2 or len({(p.lng, p.lat) for p in self.polyline}) < 2):
            raise ValueError('A nonzero road leg requires at least two distinct path points')
        return self


class RouteGap(BaseModel):
    stop_id: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=600)


class BrowserRoutePlan(BaseModel):
    day_number: int = Field(default=1, ge=1, le=30)
    transport: Literal['walking', 'driving', 'cycling', 'mixed', 'taxi'] = 'walking'
    expected_updated_at: str | None = Field(default=None, max_length=64)
    partial: bool = False
    gaps: list[RouteGap] = Field(default_factory=list, max_length=8)
    legs: list[BrowserRouteLeg] = Field(min_length=1, max_length=8)


@app.post('/api/v1/trips/{trip_id}/plan/browser')
def save_browser_route(trip_id: str, body: BrowserRoutePlan):
    trip = load(trip_id)
    if body.expected_updated_at is not None and body.expected_updated_at != trip['updated_at']:
        raise HTTPException(409, '行程已修改，旧算路结果未保存，请重试')
    require_editable(trip, body.day_number)
    day = get_day(trip, body.day_number)
    stops = sorted(stops_on_day(trip, body.day_number), key=lambda s: s['original_order'])
    requested_transport = (trip.get('travel_profile') or {}).get('transport')
    if requested_transport and requested_transport != body.transport:
        raise HTTPException(409, '算路方式与旅行偏好不一致，请根据出行方式重新计算')
    if not body.partial and (not day['origin'].get('place') or any(not s.get('place') or not s['confirmed'] for s in stops)):
        raise HTTPException(409, '请先确认起点和当天全部地点的真实位置')
    targets = [leg.stop_id for leg in body.legs]
    if len(set(targets)) != len(targets) or targets != [s['id'] for s in stops if s['id'] in targets]:
        raise HTTPException(409, '地点已发生变化，请重新规划，原有路线已保留')
    if not body.partial and targets != [s['id'] for s in stops]:
        raise HTTPException(409, '完整路线缺少部分路段')
    indexed = {s['id']: i for i, s in enumerate(stops)}
    for leg in body.legs:
        index = indexed[leg.stop_id]
        stop = stops[index]
        previous = stops[index - 1].get('place') if index else day['origin'].get('place')
        if not previous or not stop.get('place') or not stop['confirmed']:
            raise HTTPException(409, '路段起终点尚未定位，不允许跨过未知地点直接连线')
        if leg.from_uid != previous['uid'] or leg.to_uid != stop['place']['uid']:
            raise HTTPException(409, '地图位置已发生变化，请重新规划')
        if body.transport == 'mixed' and leg.transport is None:
            raise HTTPException(422, '混合路线必须标明每段交通方式')
        expected = 'driving' if body.transport == 'taxi' else body.transport
        if body.transport != 'mixed' and leg.transport and leg.transport != expected:
            raise HTTPException(409, '路段方式与行程方式不一致')
    # Save the complete SDK route atomically; no simulated replacement on failure.
    distance = sum(leg.distance_m for leg in body.legs)
    duration = sum(leg.duration_s for leg in body.legs)
    complete = len(targets) == len(stops)
    missing_ids = {s['id'] for s in stops if s['id'] not in targets}
    reasons = {gap.stop_id: gap.reason for gap in body.gaps}
    if len(reasons) != len(body.gaps) or not set(reasons).issubset(missing_ids):
        raise HTTPException(409, '路线缺口与实际路段不一致，请重新规划')
    gaps = [{'stop_id': s['id'], 'reason': reasons.get(s['id'], '该路段尚未完成定位或算路')} for s in stops if s['id'] in missing_ids]
    day.update(status='planned' if complete else 'draft', mode='original', route={'provider': 'baidu', 'transport': body.transport,
        'complete': complete, 'gaps': gaps, 'suggested_transport': not bool(requested_transport), 'query_source': 'browser-jsapi',
        'fetched_at': datetime.now(timezone.utc).isoformat(), 'distance_m': round(distance), 'duration_s': round(duration),
        'duration_minutes': round(duration / 60), 'legs': [leg.model_dump(exclude_unset=True) for leg in body.legs],
        'warning': ('偏好尚未确定，当前是系统推荐的道路方案，不代表已确认出行方式。' if not requested_transport else '') + ('仅展示已成功算出的路段；缺失路段未连接。' if not complete else '') + '距离与折线来自百度JSAPI，混合方案的机动车段仅为道路衔接参考。'})
    for index, stop in enumerate(stops):
        stop['plan_order'] = index
    trip['stops'] = sorted(trip['stops'], key=lambda s: (s.get('day_number', 1), s['plan_order']))
    sync_status(trip)
    return save(trip, require_existing=True, expected_updated_at=trip['updated_at'])


class StartDay(BaseModel):
    day_number: int = Field(default=1, ge=1, le=30)


@app.post('/api/v1/trips/{trip_id}/start')
def start(trip_id: str, body: StartDay | None = None):
    trip = load(trip_id)
    day = get_day(trip, body.day_number if body else 1)
    if day['status'] != 'planned':
        raise HTTPException(409, '请先规划当天路线')
    day['status'] = 'active'
    sync_status(trip)
    return save(trip, require_existing=True)


class Status(BaseModel):
    status: Literal['pending', 'completed', 'skipped']


def schedule_journal(trip_id, background_tasks):
    job_id = uid()
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        row = con.execute('SELECT payload FROM trips WHERE id=?', (trip_id,)).fetchone()
        if not row:
            raise HTTPException(409, '旅程已删除，无法生成手账。')
        if json.loads(row[0])['status'] != 'finished':
            return
        con.execute('INSERT INTO journals VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(trip_id) DO UPDATE SET status=excluded.status,error=excluded.error,job_id=excluded.job_id',
                    (trip_id, 'generating', '', '', 0, job_id))
    background_tasks.add_task(generate_journal, trip_id, job_id)


async def generate_journal(trip_id, job_id):
    try:
        trip = load(trip_id)
        with connection() as con:
            rows = con.execute('SELECT mime,data,caption FROM journal_photos WHERE trip_id=? ORDER BY created_at,id', (trip_id,)).fetchall()
        photos = [{'mime': r[0], 'data': r[1], 'caption': r[2]} for r in rows]
        content, used_photos = await journal.generate(trip, photos)
        status, error = 'ready', ''
    except Exception as exc:
        content, used_photos, status = '', False, 'failed'
        error = str(exc) if isinstance(exc, RuntimeError) else '日志生成失败，请检查模型服务后重试。'
    with connection() as con:
        con.execute('UPDATE journals SET status=?,content=CASE WHEN ?=? THEN content ELSE ? END,error=?,used_photos=CASE WHEN ?=? THEN used_photos ELSE ? END WHERE trip_id=? AND job_id=?',
                    (status, status, 'failed', content, error, status, 'failed', int(used_photos), trip_id, job_id))


@app.get('/api/v1/trips/{trip_id}/journal')
def get_journal(trip_id: str):
    trip = load(trip_id)
    with connection() as con:
        row = con.execute('SELECT status,content,error,used_photos FROM journals WHERE trip_id=?', (trip_id,)).fetchone()
        photos = con.execute('SELECT id,caption,day_number,created_at FROM journal_photos WHERE trip_id=? ORDER BY created_at,id', (trip_id,)).fetchall()
    return {'status': row[0] if row else 'waiting', 'content': row[1] if row else '',
            'error': row[2] if row else '', 'used_photos': bool(row[3]) if row else False,
            'trip_finished': trip['status'] == 'finished',
            'photos': [{'id': p[0], 'caption': p[1], 'day_number': p[2], 'created_at': p[3]} for p in photos]}


@app.get('/api/v1/journal/photo-highlights')
def photo_highlights():
    """Choose up to four distinct uploaded photos across the user's trips."""
    result, seen = [], set()
    with connection() as con:
        candidates = con.execute('SELECT p.id,p.trip_id,p.caption FROM journal_photos p JOIN trips t ON t.id=p.trip_id ORDER BY RANDOM()').fetchall()
        for photo_id, trip_id, caption in candidates:
            row = con.execute('SELECT data FROM journal_photos WHERE id=? AND trip_id=?', (photo_id, trip_id)).fetchone()
            if not row:
                continue
            digest = hashlib.sha256(row[0]).digest()
            if digest in seen:
                continue
            seen.add(digest)
            result.append({'id': photo_id, 'trip_id': trip_id, 'caption': caption})
            if len(result) == 4:
                break
    return result


@app.post('/api/v1/trips/{trip_id}/journal/photos')
async def add_journal_photo(trip_id: str, background_tasks: BackgroundTasks, file: UploadFile,
                            caption: str = Form(default='', max_length=200), day_number: int = Form(default=1)):
    trip = load(trip_id)
    get_day(trip, day_number)
    data = await file.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(413, '每张照片不能超过 4MB。')
    mime = ('image/jpeg' if data.startswith(b'\xff\xd8\xff') else 'image/png' if data.startswith(b'\x89PNG\r\n\x1a\n')
            else 'image/webp' if data.startswith(b'RIFF') and data[8:12] == b'WEBP' else '')
    if not mime:
        raise HTTPException(422, '请选择 JPG、PNG 或 WebP 图片。')
    photo_id = uid()
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        row = con.execute('SELECT payload FROM trips WHERE id=?', (trip_id,)).fetchone()
        if not row:
            raise HTTPException(409, '旅程已删除，照片未保存。')
        trip = json.loads(row[0])
        get_day(trip, day_number)
        if con.execute('SELECT COUNT(*) FROM journal_photos WHERE trip_id=?', (trip_id,)).fetchone()[0] >= 8:
            raise HTTPException(422, '每段旅程最多保存 8 张照片。')
        con.execute('INSERT INTO journal_photos VALUES (?,?,?,?,?,?,?)', (photo_id, trip_id, mime, data, caption.strip(), day_number, datetime.now(timezone.utc).isoformat()))
    if trip['status'] == 'finished':
        schedule_journal(trip_id, background_tasks)
    return {'id': photo_id}


@app.get('/api/v1/trips/{trip_id}/journal/photos/{photo_id}')
def journal_photo(trip_id: str, photo_id: str):
    with connection() as con:
        row = con.execute('SELECT mime,data FROM journal_photos WHERE id=? AND trip_id=?', (photo_id, trip_id)).fetchone()
    if not row:
        raise HTTPException(404, '照片不存在')
    return Response(content=row[1], media_type=row[0], headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'})


@app.delete('/api/v1/trips/{trip_id}/journal/photos/{photo_id}')
def delete_journal_photo(trip_id: str, photo_id: str, background_tasks: BackgroundTasks):
    load(trip_id)
    with connection() as con:
        con.execute('BEGIN IMMEDIATE')
        row = con.execute('SELECT payload FROM trips WHERE id=?', (trip_id,)).fetchone()
        if not row:
            raise HTTPException(404, '这段旅程不存在')
        trip = json.loads(row[0])
        if not con.execute('DELETE FROM journal_photos WHERE id=? AND trip_id=?', (photo_id, trip_id)).rowcount:
            raise HTTPException(404, '照片不存在')
    if trip['status'] == 'finished':
        schedule_journal(trip_id, background_tasks)
    return {'deleted': True}


@app.post('/api/v1/trips/{trip_id}/journal/generate')
def regenerate_journal(trip_id: str, background_tasks: BackgroundTasks):
    if load(trip_id)['status'] != 'finished':
        raise HTTPException(409, '整段旅程完成后才能生成旅行日志。')
    schedule_journal(trip_id, background_tasks)
    return {'status': 'generating'}


@app.patch('/api/v1/trips/{trip_id}/stops/{stop_id}/status')
def set_status(trip_id: str, stop_id: str, body: Status, background_tasks: BackgroundTasks):
    trip = load(trip_id)
    was_finished = trip['status'] == 'finished'
    stop = next((s for s in trip['stops'] if s['id'] == stop_id), None)
    if not stop:
        raise HTTPException(404, '地点不存在')
    number = stop.get('day_number', 1)
    day = get_day(trip, number)
    if day['status'] not in ['active', 'finished']:
        raise HTTPException(409, '请先开始当天旅行')
    stop.update(status=body.status, checked_at=datetime.now(timezone.utc).isoformat() if body.status == 'completed' else None)
    day['status'] = 'finished' if all(s['status'] != 'pending' for s in stops_on_day(trip, number)) else 'active'
    sync_status(trip)
    saved = save(trip, require_existing=True)
    if saved['status'] == 'finished' and not was_finished:
        schedule_journal(trip_id, background_tasks)
    elif was_finished and saved['status'] != 'finished':
        with connection() as con:
            con.execute("UPDATE journals SET status='waiting',job_id=? WHERE trip_id=?", (uid(), trip_id))
    return saved


class TaskStatus(BaseModel):
    completed: bool


@app.patch('/api/v1/trips/{trip_id}/tasks/{task_id}')
def set_task(trip_id: str, task_id: str, body: TaskStatus):
    trip = load(trip_id)
    stop = next((s for s in trip['stops'] if any(t['id'] == task_id for t in s['tasks'])), None)
    if not stop:
        raise HTTPException(404, '任务不存在')
    if get_day(trip, stop.get('day_number', 1))['status'] not in ['active', 'finished']:
        raise HTTPException(409, '请先开始当天旅行')
    task = next(t for t in stop['tasks'] if t['id'] == task_id)
    task['completed'] = body.completed
    return save(trip, require_existing=True)


class Graph(BaseModel):
    edges: list[tuple[str, str, float]]
    start: str
    target: str
    blocked: list[tuple[str, str]] = []


@app.post('/api/v1/algorithms/shortest-path')
def graph(body: Graph):
    try:
        return shortest_path(body.edges, body.start, body.target, body.blocked)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
