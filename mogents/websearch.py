"""Web lookup for internet memes the local 梗百科 doesn't know (no API key).

What we send: only the player's own message (2–30 chars), never his name or session, with a generic browser UA.
What we fetch: the search engines' suggestion lists (Baidu + 360, in parallel). From this machine a full result page
takes 2–4.5 s (360 mobile, first byte ~2 s) and Bing's HTML/RSS results are unrelated to Chinese phrases, while the
suggestion lists answer in ~0.45 s and carry the signal we need: a meme autocompletes to 「…是什么梗」「…表情包」
「…原视频」, an ordinary sentence to everyday questions (「…可以洗澡吗」「…英文怎么说」).
Privacy: text and results stay in memory (LRU, 200 entries). Nothing here is logged: no query, no URL, no error text.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import urllib.parse
from collections import OrderedDict

import httpx

# httpx logs every request line (with the full URL) at INFO; a search URL carries the player's text
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'
_client = httpx.AsyncClient(
    headers={'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9', 'Accept': 'application/json,text/javascript,*/*;q=0.8'},
    timeout=httpx.Timeout(2.0), follow_redirects=False,
    limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=90))


def _baidu(txt):
    return [str(x) for x in json.loads(txt)[1]]


def _so(txt):
    return [str(x.get('word', '')) for x in json.loads(txt).get('result', [])]


SOURCES = (
    ('https://suggestion.baidu.com/su?action=opensearch&ie=utf-8&wd=', _baidu, 'https://suggestion.baidu.com/'),
    ('https://sug.so.360.cn/suggest?encodein=utf-8&encodeout=utf-8&format=json&word=', _so, 'https://sug.so.360.cn/'),
)
CACHE: OrderedDict[str, list[str]] = OrderedDict()
_warm_at = 0.0


def _key(text):
    return re.sub(r'[\s\W_]+', '', (text or '').lower())


async def _one(base, parse, q):
    r = await _client.get(base + urllib.parse.quote(q))
    return [s.strip()[:40] for s in parse(r.text) if s and s.strip()][:8]


async def lookup(text: str, budget: float = 1.2) -> list[str]:
    """→ up to 12 suggestion strings (both engines, de-duplicated); [] if nothing came back within budget."""
    key = _key(text)
    if key in CACHE:
        CACHE.move_to_end(key)
        return CACHE[key]
    tasks = [asyncio.ensure_future(_one(base, parse, text)) for base, parse, _ in SOURCES]
    done, pending = await asyncio.wait(tasks, timeout=budget)
    for p in pending:
        p.cancel()
    out, seen = [], set()
    for t in tasks:                                   # keep the engines' order: Baidu first, then 360
        if t in done and not t.cancelled() and t.exception() is None:
            for s in t.result():
                k = _key(s)
                if k and k not in seen:
                    seen.add(k); out.append(s)
    out = out[:12]
    if out and not pending:                           # a full answer: keep it (partial / empty ones may improve next time)
        CACHE[key] = out
        if len(CACHE) > 200:
            CACHE.popitem(last=False)
    return out


async def warm():
    """keep the TLS connections open (a cold first request takes ~1.7 s, more than the whole budget)"""
    global _warm_at
    if time.time() - _warm_at < 45:
        return
    _warm_at = time.time()
    for _, _, root in SOURCES:
        try:
            await _client.get(root, timeout=3)
        except Exception:
            pass


# ---------------------------------------------------------------- deep look-up (梗积累, docs/lore.md §8)
# Only when the turn call's judge was unsure. One results page from each of two mobile engines, in parallel, within the
# budget (from this machine 0.6–2.6 s). Same privacy rules: only the line itself (2–30 chars), generic UA, nothing logged,
# results in memory only. The page's result lines are reduced to a count: how many result lines carry the phrase next to
# 梗 / 网络用语 / 流行语 / 表情包 / 鬼畜 (an ordinary sentence gets 0; 「…是什么意思」 alone doesn't count).
DEEP_UA = 'Mozilla/5.0 (Linux; Android 12; Pixel 6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36'
_deep_client = httpx.AsyncClient(
    headers={'User-Agent': DEEP_UA, 'Accept-Language': 'zh-CN,zh;q=0.9'}, timeout=httpx.Timeout(4.5), follow_redirects=True,
    limits=httpx.Limits(max_connections=8, max_keepalive_connections=4, keepalive_expiry=60))
DEEP_PAGES = ('https://m.sogou.com/web/searchList.jsp?keyword=', 'https://m.so.com/s?q=')
_MEME_MK = re.compile(r'梗|网络用语|网络流行语|流行语|表情包|鬼畜|热词')
_TAG = re.compile(r'<script.*?</script>|<style.*?</style>', re.S)
DEEP_CACHE: OrderedDict[str, int] = OrderedDict()


async def _deep_one(base, q):
    r = await _deep_client.get(base + urllib.parse.quote(q))
    txt = _TAG.sub('', r.text[:600000])
    n = 0
    for line in re.sub(r'<[^>]+>', '\n', txt).split('\n'):
        line = line.strip()
        if line and len(line) < 120 and q in line and _MEME_MK.search(line.replace(q, '', 1)):
            n += 1
    return n


async def deep(text: str, budget: float = 4.5) -> int:
    """→ the larger per-engine count of meme-marked result lines (0 = looks ordinary, ≥2 = people pass it round); -1 = no page came back"""
    q = (text or '').strip()[:30]
    key = _key(q)
    if key in DEEP_CACHE:
        DEEP_CACHE.move_to_end(key)
        return DEEP_CACHE[key]
    tasks = [asyncio.ensure_future(_deep_one(base, q)) for base in DEEP_PAGES]
    done, pending = await asyncio.wait(tasks, timeout=budget)
    for p in pending:
        p.cancel()
    got = [t.result() for t in tasks if t in done and not t.cancelled() and t.exception() is None]
    if not got:
        return -1
    n = max(got)
    DEEP_CACHE[key] = n
    if len(DEEP_CACHE) > 200:
        DEEP_CACHE.popitem(last=False)
    return n
