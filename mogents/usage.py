"""Daily token counts for the Momo admin panel. Never retain messages or credentials.

Aggregated per local day into state/usage/YYYY-MM-DD.json (atomic replace, flushed every ~10 s and on shutdown):
totals, per purpose, per hour, per model, error classes. Never any prompt or response text, never keys.
Respects MOMO_STATE like board.py / sessionlog.py.

Optional cost estimate (admin panel only, computed on read, never stored): prices per million tokens from env
MOMO_PRICE_HIT / MOMO_PRICE_MISS / MOMO_PRICE_OUT (+ MOMO_PRICE_CUR, default ¥) or server/prices.json
{"currency": "¥", "hit": .., "miss": .., "out": ..}. Nothing configured = no estimate.
"""
from __future__ import annotations

import asyncio
import contextvars
from copy import deepcopy
import json
import logging
import os
import re
import tempfile
import threading
import time

HERE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'server'))
STATE_DIR = os.environ.get('MOMO_STATE') or os.path.join(HERE, 'state')
ROOT = os.path.join(STATE_DIR, 'usage')
PRICES_JSON = os.path.join(HERE, 'prices.json')
DAY_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
FIELDS = ('calls', 'http', 'errors', 'prompt', 'completion', 'total', 'hit', 'miss', 'unk', 'lat_ms', 'lat_n')

log = logging.getLogger('momo')
_cur: contextvars.ContextVar = contextvars.ContextVar('momo_llm_call', default=None)
DAYS: dict[str, dict] = {}            # day -> aggregate (today, and yesterday around midnight)
_dirty: set[str] = set()


def _blank():
    return {k: 0 for k in FIELDS}


def _day(day):
    d = DAYS.get(day)
    if d is None:
        d = None
        try:
            with open(os.path.join(ROOT, day + '.json'), encoding='utf-8') as f:
                d = json.load(f)                       # a restart keeps adding to today's file
        except FileNotFoundError:
            pass
        except Exception as e:
            log.info('usage load error %s', type(e).__name__)
        if not isinstance(d, dict) or d.get('v') != 1:
            d = {'v': 1, 'date': day, 'totals': _blank(), 'purposes': {}, 'hours': {}, 'models': {}, 'error_kinds': {}}
        DAYS[day] = d
        for k in [k for k in DAYS if k != day and k not in _dirty][:-1]:
            DAYS.pop(k, None)
    return d


def _num(u, k):
    try:
        v = u.get(k)
        return int(v) if v is not None else 0
    except Exception:
        return 0


def _add(b, c):
    for k in FIELDS:
        b[k] = b.get(k, 0) + c.get(k, 0)


def _commit(purpose, c, t):
    day = time.strftime('%Y-%m-%d', time.localtime(t))
    hour = time.strftime('%H', time.localtime(t))
    d = _day(day)
    _add(d['totals'], c)
    _add(d['purposes'].setdefault(purpose[:32], _blank()), c)
    _add(d['hours'].setdefault(hour, _blank()), c)
    for m, mc in c.get('_models', {}).items():
        _add(d['models'].setdefault(m[:48], _blank()), mc)
    if c.get('_err'):
        ek = d['error_kinds']
        ek[c['_err']] = ek.get(c['_err'], 0) + 1
    d['updated'] = int(time.time())
    _dirty.add(day)


def _usage_into(c, body):
    u = body.get('usage') if isinstance(body, dict) else None
    if not isinstance(u, dict):
        return
    p, o = _num(u, 'prompt_tokens'), _num(u, 'completion_tokens')
    tot = _num(u, 'total_tokens') or p + o
    hit, miss, unk = _num(u, 'prompt_cache_hit_tokens'), _num(u, 'prompt_cache_miss_tokens'), 0
    det = u.get('prompt_tokens_details')
    if 'prompt_cache_hit_tokens' not in u and 'prompt_cache_miss_tokens' not in u:
        if isinstance(det, dict) and 'cached_tokens' in det:      # the relay sometimes answers OpenAI-style
            hit = _num(det, 'cached_tokens')
            miss = max(0, p - hit)
        else:
            unk = p                                               # no cache info at all: left out of the rate
    part = {'prompt': p, 'completion': o, 'total': tot, 'hit': hit, 'miss': miss, 'unk': unk}
    for k, v in part.items():
        c[k] = c.get(k, 0) + v
    m = str(body.get('model') or 'unknown')
    mc = c.setdefault('_models', {}).setdefault(m, _blank())
    _add(mc, part)


# ---------------------------------------------------------------- hooks
_lock = threading.RLock()


def record_completion(body: dict, elapsed_ms: float):
    """to_thread propagates the current call's ContextVar into the client worker."""
    current = _cur.get()
    if current is not None:
        current["http"] = current.get("http", 0) + 1
        _usage_into(current, body)
        return
    counts = {"calls": 1, "http": 1, "lat_ms": int(elapsed_ms), "lat_n": 1}
    _usage_into(counts, body)
    with _lock:
        _commit("stage", counts, time.time())


class track:
    """async with usage.track('beat:chat'): ... — one logical LLM call (an agent run, retries included)."""

    def __init__(self, purpose):
        self.purpose = purpose

    async def __aenter__(self):
        self.c = {'_t0': time.monotonic()}
        self.tok = _cur.set(self.c)
        return self

    async def __aexit__(self, et, e, tb):
        _cur.reset(self.tok)
        c = self.c
        c['calls'] = 1
        c['lat_ms'] = int((time.monotonic() - c['_t0']) * 1000)
        c['lat_n'] = 1
        if et is not None:
            c['errors'] = 1
            c['_err'] = 'Timeout' if et in (asyncio.TimeoutError, TimeoutError, asyncio.CancelledError) else et.__name__[:40]
        with _lock:
            _commit(self.purpose, c, time.time())
        return False


# ---------------------------------------------------------------- storage
def flush():
    with _lock:
        _flush()


def _flush():
    for day in list(_dirty):
        d = DAYS.get(day)
        if d is None:
            _dirty.discard(day)
            continue
        try:
            os.makedirs(ROOT, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=ROOT, prefix='.usage.', suffix='.tmp')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    json.dump(d, f, ensure_ascii=False, separators=(',', ':'))
                    f.flush(); os.fsync(f.fileno())
                os.replace(tmp, os.path.join(ROOT, day + '.json'))
                _dirty.discard(day)
            except Exception:
                try: os.unlink(tmp)
                except Exception: pass
                raise
        except Exception as e:
            log.info('usage write error %s', type(e).__name__)


async def flusher():
    while True:
        await asyncio.sleep(10)
        flush()


def read_day(day):
    """the aggregate for a day (memory first, so the panel sees calls not flushed yet); None if no file"""
    if not DAY_RE.match(day or ''):
        return None
    with _lock:
        if day in DAYS:
            return deepcopy(DAYS[day])
    try:
        with open(os.path.join(ROOT, day + '.json'), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def days():
    with _lock:
        out = set(DAYS)
    try:
        out |= {e.name[:-5] for e in os.scandir(ROOT) if e.name.endswith('.json') and DAY_RE.match(e.name[:-5])}
    except FileNotFoundError:
        pass
    return sorted(out, reverse=True)


def prices():
    """{'currency', 'hit', 'miss', 'out'} per million tokens, or None if not configured"""
    env = {k: os.environ.get('MOMO_PRICE_' + k.upper()) for k in ('hit', 'miss', 'out')}
    src = None
    if all(env.values()):
        src = {**env, 'currency': os.environ.get('MOMO_PRICE_CUR', '¥')}
    elif os.path.exists(PRICES_JSON):
        try:
            with open(PRICES_JSON, encoding='utf-8') as f:
                src = json.load(f)
        except Exception:
            src = None
    if not isinstance(src, dict):
        return None
    try:
        return {'currency': str(src.get('currency') or '¥')[:4], 'hit': float(src['hit']), 'miss': float(src['miss']), 'out': float(src['out'])}
    except Exception:
        return None


def cost(b, pr):
    if not pr or not b:
        return None
    return round((b.get('hit', 0) * pr['hit'] + b.get('miss', 0) * pr['miss'] + b.get('completion', 0) * pr['out']) / 1e6, 4)
