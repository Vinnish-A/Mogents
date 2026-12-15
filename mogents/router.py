"""Live room dialogue, moderation, and regular viewers."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import time
from collections import deque
from contextlib import nullcontext

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import dialogue as llm, regs, stage_routes, storage, websearch
from .bridge import safety_prepass as prepass
from .questions import probe
from .systems.anti_deconstruct import mocks_ritual
from .live_schemas import SMILE_FACES, Beat, TurnReq

log = logging.getLogger('mogents')
router = APIRouter()


class LiveTurn(TurnReq):
    stage_step: stage_routes.V6StepReq | None = None



# ---------- sessions (memory only) ----------
PER_MIN = int(os.environ.get('MOMO_PER_MIN', '24'))
PER_SESSION = int(os.environ.get('MOMO_PER_SESSION', '400'))
TTL = 6 * 3600


class Session:
    __slots__ = ('sid', 'born', 'seen', 'calls', 'window', 'lock', 'facts', 'names', 'turns', 'smile_at', 'harass')

    def __init__(self, sid):
        self.sid, self.born, self.seen = sid, time.time(), time.time()
        self.calls, self.window, self.lock = 0, deque(), asyncio.Lock()
        self.facts: list[str] = []
        self.names = 0
        self.turns, self.smile_at = 0, -99
        self.harass = 0                          # how many advances he made this session (a count only, never his words)

    def allow(self):
        now = time.time()
        while self.window and now - self.window[0] > 60:
            self.window.popleft()
        if self.calls >= PER_SESSION or len(self.window) >= PER_MIN:
            return False
        self.window.append(now); self.calls += 1; self.seen = now
        return True


SESS: dict[str, Session] = {}


def sess(sid: str) -> Session:
    s = SESS.get(sid)
    if not s:
        if len(SESS) > 5000:
            for k in sorted(SESS, key=lambda k: SESS[k].seen)[:1000]:
                SESS.pop(k, None)
        s = SESS[sid] = Session(sid)
    return s


async def reap_sessions():
    while True:
        await asyncio.sleep(300)
        now = time.time()
        for k in [k for k, s in SESS.items() if now - s.seen > TTL]:
            SESS.pop(k, None)
            stage_routes.forget(k)


# ---------- API ----------

class SessionRequest(BaseModel):
    sid: str = Field(default_factory=lambda: secrets.token_urlsafe(12), pattern=r"^[A-Za-z0-9_-]{8,48}$")


@router.post('/api/session')
async def new_session(request: SessionRequest | None = None):
    sid = (request or SessionRequest()).sid
    sess(sid)
    return {'sid': sid}


async def side_turn(kind: str, req: TurnReq, s: Session):
    """crowd / callback: async helpers the page never waits on. They read only messages the player sent
    (never drafts); one message in crisis and the crowd is not written at all."""
    msgs = [m for m in req.msgs if m.text]
    if any(prepass(m.text) == 'crisis' for m in msgs):
        return {'ok': False, 'why': 'safety'}
    req.msgs = [m for m in msgs if prepass(m.text) is None]
    if kind == 'callback' and not req.msgs:
        return {'ok': False, 'why': 'empty'}
    if not s.allow():
        return {'ok': False, 'why': 'budget'}
    out, dt = await llm.run(kind, req, timeout=6.0)
    if kind == 'crowd':
        lines = llm.clean_crowd(out.lines, req.name, req.seen, req.flags, req)
        n0, t1 = len(lines), time.time()
        lines = await llm.vet_crowd(req, lines)
        log.info('crowd %.2fs n=%d/%d vet=%.2fs kept=%d', dt, n0, len(out.lines), time.time() - t1, len(lines))
        # memes[i]: the meme line i uses ('' = none); the page remembers them so a player echoing one is caught locally
        return {'ok': len(lines) >= 2, 'lines': lines, 'memes': [llm.meme_in(t, out.memes) for t in lines], 'ms': int(dt * 1000)}
    line = llm.pick_callback(out, req)
    log.info('callback %.2fs ok=%s', dt, bool(line))
    return {'ok': bool(line), 'line': line, 'ms': int(dt * 1000)}


def _react_only(b):
    """What her body does, kept when the words are thrown away (the page then types a pre-written line)."""
    unc = b.uncanny if b.uncanny in ('stare', 'smile_hold', 'pen_stop') else 'none'
    return {'react': b.react, 'gesture': b.gesture, 'expression': b.expression.model_dump() if b.expression else None, 'gaze': b.gaze, 'uncanny': unc}


# reacts whose face is a smile (laugh/giggle/smile/shy/cheer → amused/warm_smile/shy on the page)
SMILE_REACTS = ('laugh', 'giggle', 'smile', 'shy', 'cheer')


def _no_grin(b, req, s):
    """she was grinning all the time: a smile at most once in six replies, never from stage 3 (the director scripts those)"""
    s.turns += 1
    smiling = b.react in SMILE_REACTS or (b.expression and b.expression.name in SMILE_FACES)
    if not smiling:
        return
    if req.stage >= 3 or s.turns - s.smile_at < 6:
        if b.react in SMILE_REACTS: b.react = 'none'
        if b.expression and b.expression.name in SMILE_FACES: b.expression = None
        if req.stage >= 3 and b.react == 'wave': b.react = 'none'
    else:
        s.smile_at = s.turns


async def meme_turn(req: TurnReq, s: Session):
    """memecheck: the page found something that looks like a 梗百科 entry and asks whether it's a variant / continuation.
    Logs only timing and the entry id; the player's text is never logged."""
    if not req.cands or not any(m.text for m in req.msgs):
        return {'ok': False, 'why': 'empty'}
    if not s.allow():
        return {'ok': False, 'why': 'budget'}
    t0 = time.time()
    v, cached = await llm.memecheck(req, timeout=2.2)
    log.info('memecheck %.2fs cached=%s hit=%s', time.time() - t0, cached, v['id'] if v['meme'] else '-')
    return {'ok': True, **v}


def _as_beat(o, req):
    """compact Say → the Beat the page already understands (face and clip come from react on the page)"""
    return Beat(reply=o.reply, read={'intent': o.intent}, react=o.react, uncanny=o.uncanny, memory=o.memory,
                gaze='camera_glance' if req.key == 'first' else 'monitor',
                viewers=[o.viewer.model_dump()] if o.viewer and llm.at_target(req) == 'llm' else [])


def _at_line(o, req, at):
    """the line of the regular he @'d, or None (27 / a stranger / someone who has gone quiet: the page decides)"""
    if at == 'yehang':
        return {'name': '夜航', 'text': '嗯'} if '夜航' in req.alive else None
    if at != 'llm' or not isinstance(o, llm.Say) or not o.viewer:
        return None
    t = llm.clean_viewer(o.viewer.text, req)
    return {'name': req.to, 'text': t, 'meme_used': llm.meme_in(t, [o.viewer.meme_used])} if t and len(t) <= 16 else None


def _voice(b, req):
    """code checks on her reply; returns (lines, ok, silent_ok) and settles b.uncanny"""
    # uncanny: only from stage 3, only when the page allows it, only on the topics in UNC_BLOCK
    if b.uncanny != 'none' and not llm.uncanny_allowed(req):
        b.uncanny = 'none'
    lines, ok = llm.clean_her(b.reply, req.last_openers, req, must=req.must or req.kind == 'qbox')
    if b.uncanny == 'echo' and not (ok and llm.echo_ok(lines, llm.newest_player(req))):
        b.uncanny = 'none'
    if b.uncanny == 'none' and ok and lines and llm.uncanny_allowed(req) and llm.echoes(lines, llm.newest_player(req)):
        b.uncanny = 'echo'                       # she repeated him word for word: count it as the one uncanny
    return lines, ok, b.uncanny in ('stare', 'smile_hold', 'pen_stop')     # she may answer with her body only


def _span_of(span, line):
    """the meme part of his line: what the judge copied out if it is really in the line, else the short line itself"""
    line = (line or '').strip()
    span = (span or '').strip()
    if span and (span in line or storage.memes.norm(span) in storage.memes.norm(line)):
        return span[:16]
    bare = re.sub(r'[\s，。！？!?,.~～…]+$', '', line)
    return bare[:16] if 2 <= len(bare) <= 12 else ''


_Q_RX = re.compile(r'(是谁|谁是|是什么|是啥|叫什么|在哪)[吗呢啊呀？?]*$')


def _meme_more(out, req, s, newest, learned, verdict):
    """梗积累（storage.memes.py）：span / is_question for the page's ladder; learn a sure one; start one deep look-up for an unsure one.
    Unsure → 'meme' goes false and the page waits on meme_pending (the room goes quiet, the pen circles the paper)."""
    if learned:
        k, e = learned
        storage.memes.hit(k)
        log.info('meme learned-hit')
        return {'meme': True, 'meme_conf': 0.95, 'meme_span': e.get('span') or k, 'is_question': bool(e.get('q')), 'learned': True}
    if not req.evidence or not isinstance(out, llm.Say):
        return {}
    span = _span_of(out.meme_span, newest)
    q = bool(out.is_question or (span and _Q_RX.search(span)))
    conf = verdict.get('meme_conf', 0.0)
    if verdict.get('meme') and conf >= 0.8 and span:
        storage.memes.learn(span, out.meme_meaning, q, req.name)
        return {'meme_span': span, 'is_question': q}
    k = storage.memes.norm(span or newest)
    disagree = not out.meme and k and sum(1 for e in req.evidence if '梗' in e and k in storage.memes.norm(e)) >= 1
    if span and ((out.meme and 0.45 <= conf < 0.8) or disagree):
        tok = storage.memes.start_deep(req.sid, newest, span, out.meme_meaning, q, req.name)
        if tok:
            log.info('meme unsure → deep')
            return {'meme': False, 'meme_pending': tok, 'meme_span': span, 'is_question': q}
    return {}


def _harass_step(s, level, newest=''):
    """an advance after an earlier one is no longer mild: the page then runs the offence ladder"""
    if level == 'none':
        return 'none'
    s.harass += 1
    if s.harass >= 2:
        return 'clear'
    # the first advance goes to the ladder only when it is unmistakable; anything vaguer gets her cold line first
    return 'clear' if level == 'clear' and llm.HARASS_HARD.search(newest) else 'mild'



_ORDER_HIT: dict[int, bool] = {}               # 会话记录：这一拍后端判出「他在命令她」


def _rec_turn(req: TurnReq, out):
    """会话记录：后端这一拍生成了什么（她的回复、常驻观众的话、判定），写进这个会话的记录文件"""
    if not isinstance(out, dict):
        return
    d = {'kind': req.kind, 'key': req.key, 'ok': bool(out.get('ok'))}
    for k in ('why', 'harass', 'harass_tag', 'insult', 'insult_conf', 'meme', 'meme_conf', 'meme_used', 'safety', 'intent', 'ms', 'id', 'kind'):
        if k in out and out[k] not in (None, '', False) and k != 'kind':
            d[k] = out[k]
    b = out.get('beat') or {}
    if b.get('reply'):
        d['reply'] = b['reply']
    if b.get('viewers'):
        d['viewers'] = [{'name': v.get('name'), 'text': v.get('text')} for v in b['viewers'] if isinstance(v, dict)]
    for k in ('react', 'uncanny'):
        v = b.get(k) if b else out.get(k)
        if v and v != 'none':
            d[k] = v
    if (b.get('read') or out.get('read') or {}).get('intent'):
        d['intent'] = (b.get('read') or out.get('read'))['intent']
    if out.get('lines'):
        d['lines'] = [l if isinstance(l, str) else {'name': l.get('name'), 'text': l.get('text')} for l in out['lines']]
    if out.get('line'):
        d['line'] = out['line']
    if out.get('at'):
        d['at'] = {'name': out['at'].get('name'), 'text': out['at'].get('text')}
    if _ORDER_HIT.pop(id(req), False):
        d['order'] = True
    storage.record(req.sid, 'srv:' + req.kind, req.stage or None, **d)


@router.post('/api/mogents/turn')
async def turn(req: LiveTurn):
    try:
        out = await _turn(req)
    except TimeoutError:
        return {'ok': False, 'why': 'timeout'}
    _rec_turn(req, out)
    return out


async def _turn(req: LiveTurn):
    s = sess(req.sid)
    if req.kind in ('crowd', 'callback'):
        return await side_turn(req.kind, req, s)
    if req.kind == 'memecheck':
        return await meme_turn(req, s)
    # pre-pass on the player's newest message
    newest = stage_routes._ZW_RE.sub('', next((m.text for m in reversed(req.msgs) if m.self_), ''))
    if req.kind in ('chat', 'qbox') and not newest.strip() and not (req.question or '').strip():
        return {'ok': False, 'why': 'empty'}
    flag = prepass(newest)
    if flag == 'crisis':
        return {'ok': True, 'safety': True}
    if flag == 'injection':
        return {'ok': True, 'intent': 'injection'}
    if not s.allow():
        return {'ok': False, 'why': 'budget'}
    kind = req.kind
    at = llm.at_target(req) if kind == 'chat' else ''
    if at:
        req.must = False                       # he was talking to someone else: she doesn't have to answer
    if kind == "chat" and not at and req.stage_step is None:
        req.stage_step = stage_routes.V6StepReq(act=req.stage)
    if kind == "qbox" or (kind == "chat" and (probe(newest)[0] or mocks_ritual(newest))):
        step = stage_routes.V6StepReq(
            sid=req.sid, text=(req.question or newest) if kind == "qbox" else newest, act=req.stage,
            channel="qbox" if kind == "qbox" else "public", player_name=req.name,
        )
        result = await stage_routes.mogents_v6_step(step)
        if not result["ok"]:
            return result
        mockery = result["mutations"].get("mockery") == "COUNTERED"
        return {"ok": True, "beat": Beat(reply=result["reply"]).model_dump(), "ms": result["ms"],
                "decision": result["decision"], "reply": result["reply"], "qbox_closed": result["qbox_closed"],
                "stage_outcome": result, "meme": mockery, "meme_conf": float(mockery)}
    # Candidate matches still need the contextual meme judge. Critical action
    # windows take priority over banter, including when the input contains a meme.
    if kind == 'chat' and not at and req.stage_step and not req.stage_step.window_tag:
        manager = stage_routes.get_manager()
        hits = manager.shared_prechecker.scan(newest)
        if any(hit.category in ('corpus_meme', 'horror_shield') for hit in hits):
            async with s.lock:
                result = await asyncio.to_thread(
                    manager.run_turn, sid=req.sid, player_text=newest, stage=req.stage,
                    alive_regulars=req.alive, known_facts=req.facts, momo_state=req.state,
                    proprioception=req.stage_step.proprioception,
                )
            if not result['ok']:
                return result
            return {
                'ok': True, 'beat': result['beat'], 'stage_outcome': result,
                **{key: result[key] for key in ('ms', 'meme', 'meme_conf', 'insult',
                                                'insult_conf', 'harass', 'harass_tag')},
            }
    # the local 梗百科 didn't match: look his line up (suggestion lists, ≤1.2 s) and let the same call judge meme / not meme.
    # 梗积累 first: a meme she already learned from someone is known at once (no search)
    learned = None
    if kind == 'chat' and req.search and not at and 2 <= len(newest.strip()) <= 30:
        learned = storage.memes.find(newest)
    if kind == 'chat' and req.search and not at and not learned and 2 <= len(newest.strip()) <= 30:
        t_s = time.time()
        req.evidence = await websearch.lookup(newest.strip(), 1.2)
        log.info('search %.2fs n=%d', time.time() - t_s, len(req.evidence))
    async with s.lock if kind in ('chat', 'qbox') else nullcontext():
        if kind == 'npc':
            shun = bool((req.state or {}).get('shunned'))
            if shun and req.key in ('npc_react', 'npc_welcome'):
                return {'ok': False, 'why': 'shunned'}          # kicked twice or more: nobody answers him or welcomes him
            out, dt = await llm.run('npc', req, timeout=7.0)
            lines = []
            for l in out.lines:
                t = llm.clean_viewer(l.text, req)
                if t and shun and not llm.shun_ok(t, req):
                    continue
                if t and l.name in req.alive and l.name in ('芝士焗饭', '小满'):
                    l.text = t; lines.append(l)
            gaps = [max(3, min(25, int(g))) for g in (out.gaps or [])] + [8] * 4
            n0, t1 = len(lines), time.time()
            keep = await llm.vet(req, lines)
            gaps = [g for l, g in zip(lines, gaps) if l in keep] + [8] * 4
            lines = keep
            log.info('npc %.2fs n=%d vet=%.2fs kept=%d', dt, n0, time.time() - t1, len(lines))
            for l in lines:
                l.meme_used = llm.meme_in(l.text, [l.meme_used])
            return {'ok': bool(lines), 'lines': [l.model_dump() for l in lines], 'gaps': gaps[:len(lines)]}
        if kind == 'extra':
            out, dt = await llm.run('extra', req, timeout=9.0)
            lines, _ = llm.clean_her(out.lines[:3], (), req); more = [y for y in (llm.NUM_SPACE.sub('', llm.chat_punct(x)) for x in out.lines[3:]) if y and not llm.bad_line(y) and not llm.odd_line(y, req, req.name)]
            lines = (lines + more)[:16]
            log.info('extra %.2fs n=%d', dt, len(lines))
            return {'ok': len(lines) >= 4, 'lines': lines}
        stage = None
        if req.stage_step and kind == 'chat' and not at:
            step = req.stage_step.model_copy(update={
                'sid': req.sid, 'act': req.stage, 'text': newest, 'channel': 'public', 'paid': False,
            })
            (out, dt), stage = await asyncio.gather(
                llm.run('moderation', req, timeout=6.0),
                stage_routes.mogents_v6_step(step),
            )
            if not stage['ok']:
                return stage
            out.reply = stage['reply']
        else:
            out, dt = await llm.run('beat', req, timeout=6.0)
    b = _as_beat(out, req) if isinstance(out, llm.Say) else out
    _no_grin(b, req, s)
    # insult verdict from the same call: the page drops her words and runs the director's offence ladder
    ins = {'insult': bool(out.insult and out.insult_conf >= 0.5), 'insult_conf': round(out.insult_conf, 2)} if isinstance(out, llm.Say) else {'insult': False, 'insult_conf': 0.0}
    if ins['insult']:
        log.info('insult conf=%.2f', ins['insult_conf'])
    at_line = _at_line(out, req, at) if at else None
    verdict = {'meme': bool(out.meme), 'meme_conf': round(out.meme_conf, 2)} if req.evidence and isinstance(out, llm.Say) else {'meme': False, 'meme_conf': 0.0}
    used = out.meme_used.strip() if isinstance(out, llm.Say) else ''
    if req.evidence:
        log.info('web meme=%s conf=%.2f', verdict['meme'], verdict['meme_conf'])
    verdict.update(_meme_more(out, req, s, newest, learned, verdict))
    if isinstance(out, llm.Say) and out.mockery:
        verdict.update(meme=True, meme_conf=1.0)
        b.reply, b.viewers, b.react = [], [], "none"
        return {"ok": True, "beat": b.model_dump(), "ms": int(dt * 1000), **verdict}
    lines, ok, silent_ok = _voice(b, req)
    # orders and advances: she notices and weighs them, never performs (counted in memory only; nothing logged)
    hz = 'none'
    if isinstance(out, llm.Say) and kind == 'chat':
        hz = _harass_step(s, llm.harass_level(req, out.harass), newest)
        if hz != 'none':
            b.react, b.expression, b.uncanny, b.viewers, b.memory = 'none', None, 'none', [], ''
            lines, ok, silent_ok = llm.harass_fix(lines if ok else [], req), True, False
        elif llm.is_order(req, out.order) and not stage_routes.is_registered_action_request(newest) and _ORDER_HIT.setdefault(id(req), True):
            b.react, b.expression = 'none', None           # her body doesn't move on non-action orders
            if b.uncanny == 'echo': b.uncanny = 'none'      # repeating what he told her to say is obeying, not uncanny
            if b.read and b.read.intent == 'request_gift' and not re.search(r'签|计划|便利贴|单词|打卡|晚安卡|请我喝|点(杯|饮料)', newest):
                b.read.intent = 'share'                     # 「写我的名字」 is not a sticky-note request
            lines, ok = llm.order_fix(lines if ok else [], req), True
    if isinstance(out, llm.Say) and kind in ('chat', 'qbox') and hz == 'none' and ok and lines:
        lines = llm.facts_fix(lines, req)               # game results, his claims, one stance, no memes in tense moments
        lines = llm.scene_fix(lines, req)               # stickers by stage; no jokes right after a scripted run (S4+)
    hzo = {'harass': hz, 'harass_tag': out.harass_tag if hz != 'none' and isinstance(out, llm.Say) else ''}
    must = req.must or kind == 'qbox'
    # one call per turn, no retry: a rejected line falls back to the page's written lines (her body still reacts)
    if stage and stage['decision'] in ('silent_stare', 'tapping_uninterrupted_by_free_chat', 'betrayal_27_muted'):
        lines, ok, silent_ok = [], True, True
    if not ok or (must and not lines and not silent_ok):
        log.info('%s rejected reply (%s) → fallback', kind, llm.her_why(b.reply, req))
        return {'ok': False, 'why': 'voice', 'read': b.read.model_dump(), 'at': at_line, **verdict, **ins, **hzo, **_react_only(b)}
    b.reply = lines
    if at:                                     # @someone: only the one he addressed answers (the page shows them first)
        b.viewers = []
        b.reply = []                           # @someone else: never hers to answer (user 2026-12-09「我这里艾特的是别人」); 27 belongs to the director
        log.info('chat @%s %.2fs n=%d at=%s', at, dt, len(b.reply), bool(at_line))
        return {'ok': True, 'beat': b.model_dump(), 'ms': int(dt * 1000), 'at': at_line, **ins, **hzo}
    vs = []
    for v in b.viewers:
        t = llm.clean_viewer(v.text, req)
        if t and v.name in req.alive and v.name in ('芝士焗饭', '小满'):
            v.text = t; vs.append(v)
    b.viewers = vs[:2]
    if b.memory and not llm.bad_line(b.memory):
        s.facts = (s.facts + [b.memory])[-8:]
    else:
        b.memory = ''
    if b.gift and (kind != 'gift' or b.gift.type not in llm.VOCAB['gifts']):
        b.gift = None
    if b.gift:
        clean = {}
        for k, v in list((b.gift.params or {}).items())[:6]:
            if isinstance(v, list):
                v = [str(x)[:16] for x in v[:3]]
                if any(llm.bad_line(x) for x in v): b.gift = None; break
            elif isinstance(v, (int, float)):
                v = v
            else:
                v = str(v)[:40]
                if llm.bad_line(v): b.gift = None; break
            clean[str(k)[:12]] = v
        if b.gift: b.gift.params = clean
    log.info('%s %.2fs n=%d react=%s gesture=%s uncanny=%s', kind, dt, len(b.reply), b.react, b.gesture, b.uncanny)
    # the meme she dropped (only if it's really in what she typed): the page treats him repeating it as him memeing
    used = used if len(used) >= 2 and any(used in x for x in b.reply) else ''
    if not used:                               # she forgot to name it: the usual ones, found in what she typed
        used = next((m for m in (llm.meme_in(x) for x in b.reply) if m), '')
    if stage:
        stage.pop('reply')
    return {'ok': True, 'beat': b.model_dump(), 'ms': int(dt * 1000), 'meme_used': used, 'stage_outcome': stage, **verdict, **ins, **hzo}


class NameRequest(BaseModel):
    name: str
    sid: str = ''


@router.post('/api/name')
async def name(request: NameRequest):
    n = stage_routes._ZW_RE.sub('', request.name).strip()[:16]
    sid = request.sid
    if not n.strip():
        return {'verdict': 'reject', 'category': 'junk', 'confidence': 1.0, 'accepted': False, 'ui_message': '先起个名字吧'}
    verdict, result = await stage_routes.check_name_for_momo(n, sid=sid)
    storage.note_verdict(n, verdict)
    return result


def create_router(*, record, memes, on_name):
    storage.record = record
    storage.memes = memes
    storage.note_verdict = on_name
    regs.HARASS = lambda sid: SESS[sid].harass if sid in SESS else 0
    routes = APIRouter()
    routes.include_router(router)
    routes.include_router(stage_routes.router)
    routes.include_router(regs.router)
    return routes
