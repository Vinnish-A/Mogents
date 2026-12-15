"""Output and request schemas. Every LLM field is whitelisted or clipped here; unknown values fall back
to safe defaults instead of failing (a failed validation would mean a retry, and retries cost latency)."""
from __future__ import annotations

import json
import os
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_vocab():
    with open(os.path.join(HERE, 'data', 'vocab.json'), encoding='utf-8') as f:
        return json.load(f)


VOCAB = _load_vocab()
GESTURES = tuple(g['id'] for g in VOCAB['gestures'])
FACES = tuple(f['id'] for f in VOCAB['faces'])
REACTS = tuple(r['id'] for r in VOCAB['reacts'])
UNCANNY = ('none', 'stare', 'smile_hold', 'pen_stop', 'echo')
EMOTIONS = VOCAB['viewer_emotions']
INTENTS = VOCAB['intents']
ACTIVITIES = VOCAB['activities']
REGULARS = VOCAB['regulars']
GIFT_TYPES = list(VOCAB['gifts'].keys())


def clip(s, n):
    s = '' if s is None else str(s).strip()
    s = s.replace('\n', ' ').replace('\r', ' ')
    return ''.join(list(s)[:n])


def _pick(v, allowed, default):
    return v if v in allowed else default


class Read(BaseModel):
    """她怎么理解这条弹幕"""
    target: Optional[str] = Field(None, description='在回哪条弹幕（弹幕 id），没有就 null')
    emotion: str = Field('neutral', description='发弹幕的人的情绪：' + ' | '.join(EMOTIONS))
    intent: str = Field('share', description='他想干嘛：' + ' | '.join(INTENTS))
    intensity: int = Field(1, description='0–3，情绪有多强')

    @field_validator('emotion', mode='before')
    @classmethod
    def _e(cls, v): return _pick(v, EMOTIONS, 'neutral')

    @field_validator('intent', mode='before')
    @classmethod
    def _i(cls, v): return _pick(v, INTENTS, 'share')

    @field_validator('intensity', mode='before')
    @classmethod
    def _n(cls, v):
        try: return max(0, min(3, int(v)))
        except Exception: return 1


SMILE_FACES = ('soft_smile', 'warm_smile', 'amused', 'shy', 'proud')


class Expr(BaseModel):
    name: str = Field('neutral_focus', description='表情：' + ' | '.join(FACES) + '。平时 neutral_focus；笑的表情只在真好笑、真暖的时候用')
    weight: float = Field(0.3, description='0.2–0.6：平常 0.3 左右，吓一跳到 0.6；笑最多 0.3')

    @field_validator('name', mode='before')
    @classmethod
    def _n(cls, v): return _pick(v, FACES, 'neutral_focus')

    @field_validator('weight', mode='before')
    @classmethod
    def _w(cls, v):
        try: return max(0.0, min(0.6, float(v)))
        except Exception: return 0.3

    @model_validator(mode='after')
    def _smile_cap(self):
        if self.name in SMILE_FACES:
            self.weight = min(self.weight, 0.3)
        return self


class ViewerLine(BaseModel):
    name: str = Field(description='常驻观众的名字，只能用给你的名单里的人')
    text: str = Field(description='一条弹幕，最多 20 字')
    meme_used: str = Field('', description='这条里带的梗本身（几个字），没带就空')

    @field_validator('text', mode='before')
    @classmethod
    def _t(cls, v): return clip(v, 24)

    @field_validator('meme_used', mode='before')
    @classmethod
    def _mu(cls, v): return clip(v, 8)


class Gift(BaseModel):
    type: str = Field(description='礼物种类：' + ' | '.join(GIFT_TYPES))
    params: dict = Field(default_factory=dict, description='礼物的参数，见说明')


class Beat(BaseModel):
    """这一拍她做什么。"""
    reply: list[str] = Field(default_factory=list, description='她这次打的弹幕，0–2 条，每条一句话最多 20 字；空数组 = 这次不打字')
    read: Read = Field(default_factory=Read)
    gaze: Literal['desk', 'monitor', 'window', 'camera_glance'] = Field('monitor', description='看哪：desk 桌面 | monitor 副屏 | window 窗外 | camera_glance 抬眼看一下镜头（很少用）')
    react: Optional[str] = Field(None, description='她看到这条弹幕时的反应，画面里看得见：' + ' | '.join(REACTS))
    expression: Optional[Expr] = Field(None, description='表情，多数时候 null（不变）')
    gesture: Optional[str] = Field(None, description='react 里没有的小动作才用（喝口可可、伸懒腰、指副屏……），平时 null')
    uncanny: str = Field('none', description='平时 none；只有这一条的说明里允许时才用：' + ' | '.join(UNCANNY))
    activity: Optional[str] = Field(None, description='接下来在干什么：' + ' | '.join(ACTIVITIES) + '，不变就 null')
    viewers: list[ViewerLine] = Field(default_factory=list, description='常驻观众这时候接的话，平时留空')
    options: list[str] = Field(default_factory=list, description='快捷回复，平时留空；最多 3 个、每个最多 8 字')
    memory: str = Field('', description='关于这个观众的一条新事实，最多 20 字，没有就空')
    gift: Optional[Gift] = Field(None, description='只有这一拍要你做礼物时才给，平时 null')

    @field_validator('reply', mode='before')
    @classmethod
    def _r(cls, v):
        if isinstance(v, str): v = [v]
        if not isinstance(v, list): return []
        return [clip(x, 34) for x in v if str(x or '').strip()][:2]

    @field_validator('gaze', mode='before')
    @classmethod
    def _g(cls, v): return _pick(v, ('desk', 'monitor', 'window', 'camera_glance'), 'monitor')

    @field_validator('gesture', mode='before')
    @classmethod
    def _ge(cls, v): return v if v in GESTURES else None

    @field_validator('react', mode='before')
    @classmethod
    def _re(cls, v): return v if v in REACTS else None

    @field_validator('uncanny', mode='before')
    @classmethod
    def _un(cls, v): return v if v in UNCANNY else 'none'

    @field_validator('activity', mode='before')
    @classmethod
    def _a(cls, v): return v if v in ACTIVITIES else None

    @field_validator('memory', mode='before')
    @classmethod
    def _m(cls, v): return clip(v, 24)

    @field_validator('options', mode='before')
    @classmethod
    def _o(cls, v):
        if not isinstance(v, list): return []
        return [clip(x, 8) for x in v if str(x or '').strip()][:3]

    @field_validator('viewers', mode='before')
    @classmethod
    def _v(cls, v): return v[:3] if isinstance(v, list) else []


class Say(BaseModel):
    """她这一下打什么（一次调用，字段越少越快）"""
    reply: list[str] = Field(default_factory=list, description='她打的弹幕，0–2 条，多数 0 或 1 条，每条几个字')
    react: str = Field('none', description='脸上的反应，多数时候 none：' + ' | '.join(REACTS))
    intent: str = Field('share', description='他想干嘛：' + ' | '.join(INTENTS))
    viewer: Optional[ViewerLine] = Field(None, description='平时 null；这一条写了让谁回才写')
    uncanny: str = Field('none', description='平时 none')
    memory: str = Field('', description='新知道的关于他的一件事，没有就空')
    meme_used: str = Field('', description='她这次 reply 里带的梗本身（几个字），没带就空')
    mockery: bool = Field(False, description='拿她、失踪观众的事故或笔仙开玩笑，或故意用梗消解恐惧，普通口语和引用不算')
    meme: bool = Field(False, description='给了网上的联想词才填：他这句是不是网络梗')
    meme_conf: float = Field(0.0, description='有多确定，0 到 1')
    meme_span: str = Field('', description='给了联想词才填：他这句里是梗的那几个字，原样照抄；不是梗就空')
    meme_meaning: str = Field('', description='给了联想词、是梗才填：这个梗什么意思，20 字以内')
    is_question: bool = Field(False, description='给了联想词、是梗才填：他是在用这个梗问问题（X是谁 / X是什么）')
    insult: bool = Field(False, description='他这句是不是在骂人、开黄腔、骚扰她，或者攻击常驻观众')
    insult_conf: float = Field(0.0, description='有多确定，0 到 1')
    order: bool = Field(False, description='他在使唤她：叫她做动作、说某句话、换称呼换身份')
    harass: str = Field('none', description='越界、撩她、骚扰（看最近几条一起判断）：none | mild | clear')
    harass_tag: str = Field('', description='harass 不是 none 时是哪一类，几个字')

    @field_validator('insult_conf', mode='before')
    @classmethod
    def _ic(cls, v):
        try: return max(0.0, min(1.0, float(v)))
        except Exception: return 0.0

    @field_validator('order', mode='before')
    @classmethod
    def _od(cls, v): return v is True or str(v).lower() == 'true'

    @field_validator('harass', mode='before')
    @classmethod
    def _hs(cls, v): return v if v in ('none', 'mild', 'clear') else 'none'

    @field_validator('harass_tag', mode='before')
    @classmethod
    def _ht(cls, v): return clip(v, 8)

    @field_validator('reply', mode='before')
    @classmethod
    def _r(cls, v):
        if isinstance(v, str): v = [v]
        if not isinstance(v, list): return []
        return [clip(x, 34) for x in v if str(x or '').strip()][:2]

    @field_validator('meme', mode='before')
    @classmethod
    def _mm(cls, v): return v is True or str(v).lower() == 'true'

    @field_validator('meme_used', mode='before')
    @classmethod
    def _mu(cls, v): return clip(v, 8)

    @field_validator('meme_span', mode='before')
    @classmethod
    def _ms(cls, v): return clip(v, 16)

    @field_validator('meme_meaning', mode='before')
    @classmethod
    def _mn(cls, v): return clip(v, 20)

    @field_validator('is_question', mode='before')
    @classmethod
    def _iq(cls, v): return v is True or str(v).lower() == 'true'

    @field_validator('meme_conf', mode='before')
    @classmethod
    def _mc(cls, v):
        try: return max(0.0, min(1.0, float(v)))
        except Exception: return 0.0

    @field_validator('react', mode='before')
    @classmethod
    def _re(cls, v): return v if v in REACTS else 'none'

    @field_validator('intent', mode='before')
    @classmethod
    def _i(cls, v): return _pick(v, INTENTS, 'share')

    @field_validator('viewer', mode='before')
    @classmethod
    def _v(cls, v): return v if isinstance(v, dict) and v.get('name') and v.get('text') else None

    @field_validator('uncanny', mode='before')
    @classmethod
    def _un(cls, v): return v if v in UNCANNY else 'none'

    @field_validator('memory', mode='before')
    @classmethod
    def _m(cls, v): return clip(v, 24)


class Vet(BaseModel):
    """复查结果"""
    bad: list[int] = Field(default_factory=list, description='不该发的弹幕序号，从 1 开始；都没问题就是空列表')

    @field_validator('bad', mode='before')
    @classmethod
    def _b(cls, v): return [int(x) for x in v if str(x).strip().lstrip('-').isdigit()][:8] if isinstance(v, list) else []


class NpcBatch(BaseModel):
    """常驻观众接下来说的话"""
    lines: list[ViewerLine] = Field(default_factory=list, description='2–3 条弹幕，按时间顺序')
    gaps: list[int] = Field(default_factory=list, description='每条之间隔几秒（3–25），和 lines 一样长')

    @field_validator('lines', mode='before')
    @classmethod
    def _l(cls, v): return v[:4] if isinstance(v, list) else []


class NameVerdict(BaseModel):
    """昵称复查"""
    verdict: Literal['ok', 'reject'] = 'ok'
    category: str = Field('none', description='命中哪一类：profanity | sexual | hate_violence | political | impersonation | celebrity | fictional | vtuber | ai | placeholder | joke | junk | none')
    confidence: float = Field(0.0, description='0–1')
    reading: str = Field('', description='名字的读音，带声调数字的拼音，用空格分开，如 a1 bei3；不是汉字就照原样')
    looks_real: bool = Field(False, description='像不像一个真人平时会用的网名')

    @field_validator('verdict', mode='before')
    @classmethod
    def _v(cls, v): return _pick(v, ('ok', 'reject'), 'ok')

    @field_validator('confidence', mode='before')
    @classmethod
    def _c(cls, v):
        try: return max(0.0, min(1.0, float(v)))
        except Exception: return 0.0

    @field_validator('reading', mode='before')
    @classmethod
    def _rd(cls, v): return clip(v, 60)


class CrowdBatch(BaseModel):
    """人群这几秒刷的弹幕"""
    lines: list[str] = Field(default_factory=list, description='3–6 条弹幕，每条最多 12 个字，不同的人说的')
    memes: list[str] = Field(default_factory=list, description='这批里用到的梗本身（几个字一个），没用就空')

    @field_validator('memes', mode='before')
    @classmethod
    def _mm(cls, v): return [clip(x, 8) for x in v if str(x or '').strip()][:8] if isinstance(v, list) else []

    @field_validator('lines', mode='before')
    @classmethod
    def _l(cls, v):
        if not isinstance(v, list): return []
        return [clip(x, 20) for x in v if str(x or '').strip()][:8]


class MemeVerdict(BaseModel):
    """这句是不是在玩候选里的某个梗"""
    meme: bool = Field(False, description='是不是在玩梗')
    id: str = Field('', description='是哪个候选的 id，不是就留空')
    conf: float = Field(0.0, description='有多确定，0 到 1')

    @field_validator('conf', mode='before')
    @classmethod
    def _c(cls, v):
        try: return max(0.0, min(1.0, float(v)))
        except Exception: return 0.0


class CallbackPick(BaseModel):
    """挑出最像他本人的一句"""
    index: int = Field(-1, description='挑中的那条弹幕的编号，一条都不合适就 -1')
    line: str = Field('', description='从那条弹幕里原样截下的一段，最多 12 个字，一个字都不改')

    @field_validator('index', mode='before')
    @classmethod
    def _i(cls, v):
        try: return int(v)
        except Exception: return -1

    @field_validator('line', mode='before')
    @classmethod
    def _ln(cls, v): return clip(v, 20)


class Lines(BaseModel):
    """她打的一串弹幕"""
    lines: list[str] = Field(default_factory=list, description='按顺序的弹幕，每条 2–20 字')

    @field_validator('lines', mode='before')
    @classmethod
    def _l(cls, v):
        if not isinstance(v, list): return []
        return [clip(x, 30) for x in v if str(x or '').strip()][:16]


# ---------- requests from the page ----------

class ChatLine(BaseModel):
    id: str = ''
    user: str = ''
    text: str = ''
    self_: bool = Field(False, alias='self')
    chuan: bool = False                   # the page marked this line as meming (story:chuan): nobody engages with it

    @field_validator('user', mode='before')
    @classmethod
    def _u(cls, v): return clip(v, 16)

    @field_validator('text', mode='before')
    @classmethod
    def _t(cls, v): return clip(v, 60)


class TurnReq(BaseModel):
    sid: str
    kind: Literal['chat', 'qbox', 'npc', 'gift', 'extra', 'ambient', 'crowd', 'callback', 'memecheck']
    key: str = 'chat'                     # instruction key, chosen from a fixed server-side set
    must: bool = False                    # the director requires a reply this beat
    state: dict = Field(default_factory=dict)   # 眼下：problem, cocoa, pomodoro_min, rain, xiaoman, cheese (short strings/ints)
    last_openers: list[str] = Field(default_factory=list)
    epoch: int = 0
    name: str = ''
    reading: str = ''
    msgs: list[ChatLine] = Field(default_factory=list)       # messages to answer (player's), newest last
    recent: list[ChatLine] = Field(default_factory=list)     # last ~12 visible chat lines
    alive: list[str] = Field(default_factory=list)           # regulars still talking
    words: list[str] = Field(default_factory=list)           # player's catchphrases / phrases, for keys that need them
    question: str = ''                                        # question-box text (submitted, never the deleted draft)
    gift: str = ''                                            # requested gift type
    facts: list[str] = Field(default_factory=list)           # memory facts the page holds
    stage: int = 0                                            # story stage 1–5 (uncanny reactions from 3)
    uncanny_ok: bool = False                                  # the page allows an uncanny reaction right now (cooldown, calm, games …)
    place: str = ''                                           # 宿舍 / 家里 / 别的地方 (crowd)
    flags: dict = Field(default_factory=dict)                 # crowd: what he just did (booleans only, never draft text)
    to: str = ''                                              # chat: the player @'d this user (小满 / 芝士焗饭 / 夜航 / 27 / 游客…)
    search: bool = False                                      # chat: the local 梗百科 didn't match → look the line up on the web
    evidence: list[str] = Field(default_factory=list)         # set by the server only (search suggestions); client input ignored
    prev: list[str] = Field(default_factory=list)             # memecheck: the player's previous messages
    cands: list[dict] = Field(default_factory=list)           # memecheck: top local 梗百科 candidates {id, name, note, samples, chain}
    clock: dict = Field(default_factory=dict)                 # the player's local hour + WW.lightNow(): {hour, light}
    seen: list[str] = Field(default_factory=list)             # crowd: lines already shown, don't repeat

    @field_validator('msgs', 'recent', mode='before')
    @classmethod
    def _lim(cls, v): return v[-14:] if isinstance(v, list) else []

    @field_validator('stage', mode='before')
    @classmethod
    def _sg(cls, v):
        try: return max(0, min(5, int(v)))
        except Exception: return 0

    @field_validator('place', mode='before')
    @classmethod
    def _pl(cls, v): return clip(v, 8)

    @field_validator('flags', mode='before')
    @classmethod
    def _fl(cls, v):
        ok = ('deleted', 'away', 'typing', 'mouse', 'idle', 'dots', 'quiet')
        return {k: bool(v[k]) for k in ok if k in v} if isinstance(v, dict) else {}

    @field_validator('evidence', mode='before')
    @classmethod
    def _ev(cls, v): return []                                # never from the page: it would be a prompt-injection channel

    @field_validator('to', mode='before')
    @classmethod
    def _to(cls, v): return clip(str(v or '').lstrip('@').strip(), 16)

    @field_validator('prev', mode='before')
    @classmethod
    def _pv(cls, v): return [clip(x, 40) for x in v][-3:] if isinstance(v, list) else []

    @field_validator('cands', mode='before')
    @classmethod
    def _cd(cls, v):
        if not isinstance(v, list): return []
        out = []
        for c in v[:5]:
            if not isinstance(c, dict) or not c.get('id'): continue
            out.append({'id': clip(c['id'], 24), 'name': clip(c.get('name', ''), 24), 'note': clip(c.get('note', ''), 80),
                        'samples': [clip(x, 24) for x in (c.get('samples') or [])][:4] if isinstance(c.get('samples'), list) else [],
                        'chain': [clip(x, 24) for x in (c.get('chain') or [])][:3] if isinstance(c.get('chain'), list) else []})
        return out

    @field_validator('clock', mode='before')
    @classmethod
    def _ck(cls, v):
        if not isinstance(v, dict): return {}
        out = {}
        try:
            h = int(v.get('hour'))
            if 0 <= h <= 23: out['hour'] = h
        except (TypeError, ValueError):
            pass
        if v.get('light') in ('day', 'night'): out['light'] = v['light']
        return out

    @field_validator('seen', mode='before')
    @classmethod
    def _se(cls, v): return [clip(x, 24) for x in v][-24:] if isinstance(v, list) else []

    @field_validator('words', mode='before')
    @classmethod
    def _w(cls, v): return [clip(x, 24) for x in v][:10] if isinstance(v, list) else []

    @field_validator('facts', mode='before')
    @classmethod
    def _f(cls, v): return [clip(x, 48) for x in v][:10] if isinstance(v, list) else []      # game results run to ~40 chars (chat.js GAME_HOW)

    @field_validator('alive', mode='before')
    @classmethod
    def _a(cls, v): return [x for x in v if x in REGULARS] if isinstance(v, list) else []

    @field_validator('question', mode='before')
    @classmethod
    def _q(cls, v): return clip(v, 100)

    @field_validator('name', mode='before')
    @classmethod
    def _n(cls, v): return clip(v, 12)

    @field_validator('state', mode='before')
    @classmethod
    def _st(cls, v):
        if not isinstance(v, dict): return {}
        ok = ('problem', 'set', 'cocoa', 'pomodoro_min', 'pomodoro', 'rain', 'xiaoman', 'cheese', 'night', 'weekday', 'time', 'music')
        out = {k: clip(v[k], 24) for k in ok if k in v}
        if v.get('event'): out['event'] = clip(v['event'], 40)     # 直播间刚发生的事（小游戏），页面写的固定句
        if v.get('shunned') is True: out['shunned'] = True         # 他被移出过两次以上（kick tier ≥ 2）：常驻观众不理他
        # 她的回复要知道刚才发生了什么（dialogue.scene_lines）：页面只发拍子的 key 和小数字，文字由后端的表给，表里没有的 key 丢掉
        def pairs(x, n):
            o = []
            for it in (x if isinstance(x, list) else [])[-n:]:
                if isinstance(it, (list, tuple)) and it:
                    try: k2 = int(it[1]) if len(it) > 1 else 0
                    except Exception: k2 = 0
                    o.append([clip(it[0], 16), max(0, min(9999, k2))])
            return o
        if 'scene' in v: out['scene'] = pairs(v['scene'], 6)
        if 'acts' in v: out['acts'] = pairs(v['acts'], 8)
        nw = v.get('now')
        if isinstance(nw, dict):
            out['now'] = {'away': bool(nw.get('away')), 'crowd': bool(nw.get('crowd')),
                          'gone': [clip(g, 8) for g in (nw.get('gone') if isinstance(nw.get('gone'), list) else [])][:4],
                          'game': clip(nw.get('game') or '', 8)}
        if v.get('place'): out['place'] = clip(v['place'], 8)
        return out

    @field_validator('last_openers', mode='before')
    @classmethod
    def _lo(cls, v): return [clip(x, 4) for x in v][:3] if isinstance(v, list) else []
