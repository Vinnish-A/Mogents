"""Interpret a single submitted message against the open Monet vocabulary."""

import re
import asyncio
import secrets
import time

from pydantic import BaseModel, Field, model_validator

from . import critical, deferred, jest
from . import dialogue as d
from . import recognition as rec
from .monet_contract import context, display, rules, speaker, timing
from .systems.orders import MENU, label, live_order
from .systems.action_requests import match_player_action_request
from .systems.small_model_decomposer import decompose_compositional_clauses


CONVINCE = "convince_芝士焗饭"


class PublicPost(BaseModel):
    q: str
    a: str


class RoomView(BaseModel):
    """What has reached this browser. Never a source for evidence or story decisions."""
    recent: list[dict] = Field(default_factory=list, max_length=40)
    public_posts: list[PublicPost] = Field(default_factory=list, max_length=12)
    dates: dict[str, str] = {}
    visitor: str = Field("", max_length=24)
    dark: float | None = None
    activity: str | None = None
    paper: tuple[int, int] = (3, 17)
    study: str = ""
    timer: str = ""
    completed: list[str] = []
    steam: bool | None = None
    games: list[str] = []

    def apply(self, current):
        current.feed = d.heard(self.recent, limit=40)
        # Do not keep the request (it also holds a private message or a draft).
        current.view_now = RoomView(**{k: getattr(self, k) for k in RoomView.model_fields if k != "recent"})
        current.visitor = self.visitor or current.visitor
        if self.dark is not None:
            current.dark = self.dark
        if self.dates:
            current.dates = self.dates
        current.paper = self.paper
        # Only actual observations. A new message may arrive after the pose has changed.
        if self.activity in d.ACTIVITY:
            trail = current.activities.copy()
            if trail and trail[-1][1] == self.activity:
                trail.pop()
            trail.append((time.monotonic(), self.activity))
            current.activities = trail
        current.activity = self.activity
        current.public_moves = [m for m in self.completed if m in d.PUBLIC_MOVES]
        current.steam = self.steam is True


class Step(RoomView):
    sid: str
    channel: str = "public"
    text: str = Field(default="", max_length=2000)
    player_name: str | None = None
    paid: bool = False
    seance: bool = False
    heard_scream: bool = False
    ghost_adopted: bool = False
    forwarded_qbox: dict[str, str] | None = None
    # An old post, or somebody else's: on the wall for everyone, never evidence.
    forwarded_post: bool = False
    seen: jest.Seen = jest.Seen()  # what the page saw him do while writing this one
    message_id: str = Field(
        default_factory=lambda: secrets.token_hex(12), min_length=1, max_length=80
    )

    @model_validator(mode="after")
    def box_length(self):
        if self.channel == "qbox" and len(self.text) > 200:
            raise ValueError("提问箱一次最多 200 字")
        return self


def report(current, event_type, message_id, line=None, **proof):
    candidates = current.session.stage()["events"]
    item = next((e for e in candidates if e["type"] == event_type), None)
    event = None
    if item:
        source = item["source"]
        event = dict(
            type=event_type,
            source=source,
            message_id=message_id,
            origin=f"{source}/{message_id}",
            confidence=1.0,
            **proof,
        )
    return current.report(event, line) and bool(event)


def action_plan(req, act, selected):
    if not req.paid or req.channel not in ("perk", "public"):
        return None
    order = live_order(req)
    if order or selected == "stretch":
        clip = order[0] if order else "stretch"
        if act == "I" and clip.startswith("twisted_"):
            return None
        action = dict(id=clip, title=req.text)
        if clip == "sip":
            action["code"] = "M59"
        if order and order[1] == "speak" and req.channel == "public":
            action["speak"] = True
        if clip != "self_stretch" and not clip.startswith("M"):
            action["clip_name"] = clip
        return dict(version=2, requested_action=action)
    anomaly = act == "IV"
    combo = decompose_compositional_clauses(req.text)
    if combo:
        return dict(
            version=2,
            decomposed_action=combo.to_decomposed_directive(
                variant="anomaly" if anomaly else "normal"
            ),
        )
    match = match_player_action_request(req.text, anomaly)
    if match and match.spec.code.startswith("M"):
        return dict(version=2, requested_action=match.to_plan_directive())


def recorded_order(session):
    """The public order immediately before the paid choice is the one that was charged."""
    pos = next((i for i, row in enumerate(session.records)
                if row["command"].get("name") == "paid_action"
                and row["command"]["op"] == "choice"), None)
    order = next((row["line"] for row in session.dialogue if row["at"] == pos), None)
    if not order or order.get("actor") or order["channel"] != "public":
        return None
    text = order["text"]
    for clip, _, _ in MENU.values():
        if text == clip:
            return dict(id=clip, clip_name=clip)
    plan = action_plan(Step(sid="order", text=text, paid=True), "I", "")
    if plan:
        return plan.get("requested_action") or plan["decomposed_action"]


def outcome(current, lines, decision="chat", **more):
    more.setdefault("motions_v2_plan", None)
    more.setdefault("qbox_closed", current.session.state.values.get("box") == "locked")
    return dict(ok=True, reply=lines, decision=decision, stage=current.view(), **more)


def stage_lines(current, *, record=False):
    """Only lines intended for the current performance, never other actors' cards."""
    session = current.session
    if current.reaction and current.reaction[0] == session.state.node:
        return current.reaction[1]
    beat = session.script.beats[session.state.node]
    lines = []
    for x in beat.examples:
        if x.mode != "literal" or x.intent or x.qa or x.channel in ("composer", "qbox"):
            continue
        ctx = context(session, x.actor, x.channel, history_limit=0)
        item = x.model_dump(exclude={"when"})
        if item in ctx["examples"]:
            name = current.screen_name(
                x.actor,
                session.state.node,
                len(session.records) + (1 if record else len(lines) + 1),
            )
            lines.append(dict(speaker=name, channel=x.channel, text=x.text))
            if record:
                display(session, ctx, x.text, ctx["examples"].index(item), x.facts)
    if session.state.node == "memory":
        for text in rules.memory(session):
            if not any(x["text"] == text for x in lines):
                lines.append(dict(speaker="寞寞", channel="tablemate", text=text))
                if record:
                    display(session, context(session, "寞寞", "tablemate", 0), text)
    return lines


def spoken(current, result, decision, actor, **extra):
    return outcome(
        current,
        d.lines(result["line"]),
        decision,
        speaker=actor,
        silent=not result["line"],
        failure=result.get("failure"),
        react=result.get("react", "none"),
        **extra,
    )


async def reaction_lines(current, decision, text):
    s = current.session
    node = s.state.node
    points = {}
    for x in s.script.beats[node].examples:
        if not x.intent and not x.qa and x.channel != "composer":
            points.setdefault((x.actor, x.channel), []).append(x.text)
    lines = []
    for (actor, channel), parts in points.items():
        out = await d.speak(
            current, actor, channel, decision=decision, message=text, goals=parts
        )
        if out["line"]:
            lines.append(dict(speaker=actor, channel=channel, text=out["line"]))
    current.reaction = (node, lines)


def pen_answer(text, reply):
    """同桌的笔先答，嘴里说的未必和纸上一样。只决定笔迹，不判留不留。"""
    if re.fullmatch(r"你(?:真|真的|到底)?是(?:不是)?寞寞(?:吗|么|嘛)?[？?。！!]*", text.strip()):
        return "identity"
    if re.search(r"你是谁|你到底是谁|叫什么名字", text):
        return "who"
    if re.search(r"你在哪|你在哪里|你在哪儿", text):
        return "here"
    if re.search(r"请回|我能走吗|可以走吗|能离开吗", text):
        return "no"
    if re.search(r"小林.*在|你在吗|看得见我|能看到我", text):
        return "present"
    if re.match(r"^(不|没|别|哪有|才没)", reply):
        return "no"
    if re.match(r"^(是|嗯|能|对|好|可以|有|当然)", reply):
        return "yes"
    return "here"


async def play(current, req, *, target="", task=""):
    if req.forwarded_qbox:
        req = req.model_copy(update={"forwarded_qbox": {
            k: v for k, v in req.forwarded_qbox.items() if k in ("q", "a")
        }})
    key = (req.channel, req.message_id)
    if key not in current.replies:
        req.apply(current)
        if (
            current.session.state.node in ("stay1", "stay2", "stay3")
            and req.forwarded_qbox is None
        ):
            req = req.model_copy(update={"channel": "tablemate", "paid": False})
            target = task = ""
        current.chatted[req.channel] = current.elapsed()
        # 他自己找来说的话还没送到，就多留一轮
        current.followups = [x for x in current.followups if x.pop("own", False)]
        current.wipe, current.pressed = False, False
        before = set(current.called)
        counts = dict(current.session.state.counts)
        asked, ticket = time.monotonic(), current.ticket
        post_events = []
        response = await handle(
            current, req, target=target, task=task, post_events=post_events
        )
        if req.seance and req.channel == "tablemate" and current.session.state.node == "memory":
            response["pen_answer"] = pen_answer(req.text, "".join(response["reply"]))
        if req.channel == "dm:芝士焗饭" and current.session.state.node == "knock":
            current.talked = current.elapsed()  # 有人跟他说着话，他就先不去开
        # 模型想得久，不占玩家的倒计时。
        if current.ticket == ticket:
            thought = max(0, time.monotonic() - asked - 3)
            current.since += thought
            if response["stage"]["remaining"] is not None:  # 页面照着这个数倒计时，也得把这几秒还给他
                response["stage"]["remaining"] += thought
        for event in post_events:
            report(current, event, req.message_id)
        current.sting(counts)
        if rules.hesitation(current.session, set(current.called) - before):
            deferred.notify(
                current,
                "芝士焗饭",
                "hesitate",
                "你听到了他的信号，但手一直在抖，没敢退。你现在还挂在直播间里，没有断网。",
            )
        if current.wipe:
            response["wipe"] = True
        if current.pressed:
            response["gray"] = current.gray("pressed")
        s = current.session
        if (
            req.channel == "qbox"
            and response["reply"]
            and not post_events
            and response["decision"] not in ("probe_digit", "probe_again")
        ):
            report(current, "box_spent", req.message_id)
        current.reconcile()
        await current.finish_messages()
        if req.channel == "qbox":
            stage = current.view()
            response.update(
                stage=stage,
                qbox_quota=stage["qbox_quota"],
                qbox_closed=stage["qbox_closed"],
            )
        elif current.followups or current.reaction or s.state.node == "dead":
            response["stage"] = current.view()

        if len(current.replies) >= 64:
            del current.replies[next(iter(current.replies))]
        current.replies[key] = response
    return current.replies[key]


async def about_the_sound(current, req, selected, line, text, understood, answer):
    """鸡叫视频最后那声尖叫。公屏上她和别人都不接，只有芝士叫他去投提问箱；
    他投了，她才含糊地答：哪一声 → 你也听见啦 → 已经没有了。"""
    said, asked = current.session.script.tables["sound"], current.sound
    report(current, "", req.message_id, line)
    if selected == "ask_sound":
        who, first = "芝士焗饭", not asked["public"]
        asked["public"] += 1
        if first:
            words = said["public"]
            current.session.apply(None, dict(actor=who, channel="public", text=words))
        else:
            words = (await d.speak(current, who, "public", message=text, understood=understood,
                                   task=said["again"], decision="chat", fallback=said["public"]))["line"]
        return outcome(current, [], selected, speaker=who, viewers=[dict(name=who, text=words)])
    if selected == "startled":
        return await answer(selected, said["startled"])
    step = max(asked["qbox"], selected == "last_sound")
    asked["qbox"] = step + 1
    if step < 3:
        words = said[("which", "heard", "gone")[step]]
        current.session.apply(None, dict(actor="提问箱", channel="qbox", text=words))
        return outcome(current, [words], selected)
    return await answer(selected, said["over"], fallback=said["gone"])


# 一句玩笑里带着这些，剧情先走
PLOT = ("plan", "leak27", "urge_leave", "visitor_alarm", "probe", "anger", "propose_signal")
MILD = ("ask_sound", "farewell", "exam", "finals", "visiting")


async def early_warning(current):
    """第一幕提前说破，27 私下来问他怎么知道的。"""
    if current.session.stage()["active"] != ("insert", "early_dm27"):
        return []
    dm = await d.speak(current, "27", "dm:27", intent="spoiler")
    return [dict(speaker="27", channel="dm:27", text=dm["line"])] if dm["line"] else []


async def jested(current, req, kind, who, selected):
    """他拿这里开玩笑或者骂人。Monet 记账，她照当前这一级回一句，第四级把他踢出去。"""
    s = current.session
    line = dict(channel="public", text=req.text.strip())
    event = rules.JESTS.get(kind) or rules.LAUGHED_AT.get(who, "")
    before = rules.rung(s)
    report(current, event, req.message_id, line, cut=timing.idling(s.state.node, current.elapsed()))
    at = len(s.records)
    rung = rules.rung(s)
    extra = []
    if selected == "spoiler":
        report(current, selected, req.message_id)
        extra = await early_warning(current)
    if rung > 3:
        return outcome(current, [], event, silent=True, speaker="寞寞", extra_lines=extra)
    if kind == "看笑话":
        rung = 1  # 对她不算事，她只是好奇地问回一句
    elif rung == before:
        rung = 0
    said, fact, failure = await jest.answer(current, rung, line["text"], req.seen)
    current.jests.append(dict(at=at, t=current.elapsed(), he=line["text"], you=said, fact=fact, out=jest.times_out(current)))
    return outcome(current, [said] if said else [], event or "chat", silent=not said, speaker="寞寞",
                   rung=0 if kind == "看笑话" else rung, failure=failure or None, extra_lines=extra)


WHOSE = re.compile("笔[^，。！？?]{0,10}(?:谁|你的|哪来)|谁的?[^，。！？?]{0,4}笔")
WAY_IN = re.compile(
    "(?:你|寞寞)[^，。！？?]{0,6}(?:门|几楼|哪间|屋子|房间)|门在哪|有(?:没有)?门|门呢"
    "|(?:怎么|怎样|能不能|可以|让我|想)[^，。！？?]{0,8}(?:进去|进来|进到|到你那|去找你|来找你|去你那|坐过来|坐过去)"
)
CLOSED_DOOR = re.compile("(?:别|不要|不准|千万)[^，。！？?]{0,4}(?:开门|出门|出去|去看)|门外|敲门")
WHEN = re.compile("怎么.{0,8}(?:知道|通知|告诉|联系|说|约)|什么时候|啥时候|几时|何时|信号|暗号|口令|说一声|喊一声")
EVIDENCE_REPLY = (
    "你现在知道了这件事。想想他为什么特地告诉你，它和你原先相信的事合不合得上。"
    "只说你此刻愿意让他知道的。"
)


async def handle(current, req, *, target="", task="", post_events):
    s = current.session
    current.draft = None
    stage = s.stage()
    channel = "public" if req.channel == "perk" else req.channel
    if (
        stage["node"] in ("pen", "lit", "called", "ready")
        and current.view()["remaining"] == 0
    ):
        current.apply(dict(op="timeout", elapsed=stage["timeout"]))
        return outcome(current, [], "expired")
    if channel in ("replay:412", "replay:655", "replay:868"):
        day = channel.split(":")[1]
        source = s.script.tables["replay_names"][day]
        if not any(e["type"] == "dm_" + day for e in stage["events"]):
            return outcome(current, [], "unavailable", notice="这条私信发不出去")
        replay = await critical.decide(current, source, channel, req.text, [])
        clue = day == "868" or replay.get("choice")
        report(
            current,
            "dm_" + day if clue else "",
            req.message_id,
            dict(channel=channel, text=req.text),
        )
        if clue and day != "868":
            # These are archived messages, including the procedurally generated clue.
            return outcome(
                current, [rules.replay_message(s, int(day))], "replay", speaker=source
            )
        reply = await d.speak(
            current,
            source,
            channel,
            task=s.script.tables["replay_self"][day] + "他问到那晚就照这个说，没写的就说记不清。别的只简短接住这句话，不提供额外线索。",
            message=req.text,
            decision="replay",
        )
        return spoken(current, reply, "replay", source)
    actor = speaker(s, channel, target)
    if actor in rules.RESIDENTS and (
        s.state.values.get("state" + actor) in ("dead", "closed")
        or actor in current.exited
        or (actor == "芝士焗饭" and channel != "public" and stage["node"] in timing.OFFLINE)
        or (
            actor == "27"
            and s.state.values.get("split")
            and stage["act"] in ("II", "III", "IV")
        )
    ):
        return outcome(
            current,
            [],
            "offline",
            notice="这条私信发不出去" if channel.startswith("dm:") else "",
        )
    if not actor:
        raise ValueError("unknown speaker")
    text = req.text.strip()
    line = dict(channel=channel, text=text) if text else None
    box = channel == "qbox"
    if box and s.state.values.get("box") == "locked":
        return outcome(current, [], "locked", qbox_closed=True)
    if stage["node"] in timing.ABSENT and req.paid and req.channel in ("public", "perk"):
        # 芝士回到屏幕前才能亲眼核对。第二单发道具，实际使用才救人。
        action = next((k for k in ("paid_action", "use_wand") if k in stage["choices"]), None)
        if not action:
            return outcome(current, [], "closed")
        report(current, "", req.message_id, dict(channel="public", text="点播了 " + label(req)))
        current.apply(dict(op="choice", name=action))
        return outcome(current, [], "unmoved")

    understood = None

    async def answer(decision, point, *, who=None, dest=None, fallback="", goals=(), **extra):
        result = await d.speak(
            current,
            who or actor,
            dest or channel,
            task=point,
            goals=goals,
            understood=understood,
            message=text,
            decision=decision,
            evidence=req.forwarded_qbox if decision in ("seen", "irrelevant") else None,
            name=req.player_name,
            split=True,
            fallback=fallback,
        )
        return spoken(current, result, decision, who or actor, **extra)

    ordered = req.paid and req.channel in ("public", "perk")
    events = [e["type"] for e in stage["events"] if e["source"] in ("player", channel)]
    if channel == "dm:芝士焗饭":
        if stage["node"] == "returned":
            events.append("open_door")  # 他话还没说完，先记下
        if stage["act"] in ("I", "II") and not current.convinced:
            events.append(CONVINCE)
    intent = event = ""
    proof = {}
    private = channel.startswith("dm:")
    adopted = private and stage["act"] == "IV" and req.ghost_adopted
    proposal = word = ""
    wait_kind = waiting = ""
    if private and stage["act"] == "V":
        return outcome(current, [], "offline", notice="这条私信发不出去")
    active = {a: w for a, w in current.signals.items() if a in s.state.bound}
    words = set(active.values()) if active else {"救我"}
    literal = ""
    if channel == "public" and not ordered and not target:
        if stage["act"] == "V" and stage["node"] in ("pen", "lit", "called", "ready"):
            literal = critical.literal(text, words)
        elif active:
            literal = critical.literal(text, words)
        if stage["node"] == "negotiate" and not literal and critical.literal(text, {"救我"}) and "unheard" not in current.reached:
            current.reached.add("unheard")   # 没人约过这一声：她替他听一听，没人应
            return outcome(current, [], "unheard")
    result = {}
    joke = dict(kind="日常", who="")
    if ordered and req.channel == "public" and stage["node"] == "request" and not live_order(req):
        result = await critical.decide(current, actor, channel, text, events, paid=True)
    elif not ordered and req.forwarded_qbox is None and not literal:
        deciding = critical.decide(current, actor, channel, text, events, heard_scream=req.heard_scream)
        if channel == "public" and "offence" in events and not critical.NOISE.fullmatch(text):
            result, joke = await asyncio.gather(deciding, jest.read(current, text))
        else:
            result = await deciding
    elif CONVINCE in events and rec.forwarded_key(s, req) is not None:
        box_said = f"我问提问箱：{req.forwarded_qbox['q']}。她自己回：{req.forwarded_qbox['a']}。{text}"
        result = await critical.decide(current, actor, channel, box_said, events)
        if result.get("choice") != CONVINCE:
            result = {}
    if result.get("failure"):
        return outcome(current, [], "unavailable", failure=result["failure"])
    selected = result.get("choice", "")
    truth = channel == "public" and result.get("truth") and not (ordered or literal)
    if joke["kind"] != "日常" and not truth and selected not in (
        PLOT if joke["kind"] == "攻击" else PLOT + MILD
    ):
        current.draft = None
        return await jested(current, req, joke["kind"], joke["who"], selected)
    reading = result.get("topic", selected)
    if reading in ("propose_signal", "pact"):
        current.proposed_words[channel] = result.get("word", "")
    if reading == "cancel":
        current.proposed_words.pop(channel, None)
    proposal_word = current.proposed_words.get(channel)
    # Hearing a proposed phrase gives the speaker context, never a signature.
    # Only Monet-bound words in 'active' can cause departures below.
    heard = literal or (proposal_word and critical.literal(text, [proposal_word]))
    if heard:
        reading = "signal" if literal == "救我" else "codeword"
    understood = critical.understanding(s, text, reading)
    understood.update(result.get("link", {}))
    if d.speaks_of_dying(text):
        understood["接话分寸"] = "他提到了死。按你的人设接，不怂恿他去做，也不说方法。"
    # The current stage can be visible before its settlement receipt arrives.
    opening = [
        x["text"]
        for x in stage_lines(current)
        if x["channel"] == channel and x["speaker"] == actor
    ]
    if opening and not s.state.active:
        understood["本场你已说过"] = opening
    if heard or result.get("word"):
        understood["口令原文"] = heard or result["word"]
        if private:
            understood["双方已立约"] = actor in s.state.bound
    if result.get("address"):
        understood["在叫谁"] = result["address"]
    if (req.seance and channel == "tablemate" and stage["node"] == "memory"
            and selected != "refuse" and pen_answer(text, "") == "identity"):
        report(current, "", req.message_id, line)
        spoken_answer = s.script.tables["seance"]["identity"]
        display(s, context(s, actor, channel, 0), spoken_answer)
        return outcome(current, [spoken_answer], speaker=actor)
    if channel == "tablemate" and selected == "clarify":
        report(current, "", req.message_id, line)
        return await answer("clarify", "")
    if (
        channel == "public"
        and not target
        and result.get("address")
        and stage["act"] != "V"
    ):
        actor = speaker(s, channel, result["address"])
        if actor == "芝士焗饭" and s.script.tables["borrowed"].get(s.state.node) == actor and (
            s.state.values["state芝士焗饭"] == "dead" or s.state.node in timing.ABSENT
        ) and "borrowed" in s.state.visited:
            # 公屏上开口的是她借的那个号，本人在私聊里
            report(current, "", req.message_id, line)
            said = await d.speak(current, "死号借用", "public", intent="challenge", decision="challenge",
                                 message=text)
            return outcome(current, [], "challenge", speaker=actor, silent=not said["line"],
                           viewers=[dict(name=actor, text=said["line"])] if said["line"] else [])
        if (
            actor in current.exited
            or s.state.values.get("state" + actor) in ("dead", "closed")
            or (actor == "27" and s.state.values.get("split"))
        ):
            return outcome(current, [], "offline")
    if selected == "scared":  # 吓着了的话，谁也不接
        report(current, "", req.message_id, line)
        return outcome(current, [], selected, silent=True)
    if selected in ("ask_sound", "sound", "last_sound", "startled"):
        return await about_the_sound(current, req, selected, line, text, understood, answer)
    topic = selected.split("_")[0] if selected in critical.OPTIONS["privacy"] else ""
    if box and result.get("seen") and stage["act"] != "I":
        # 他看见她了，不再当她是寞寞。箱子里她不能撒谎，也删不掉，只能反唇相讥一句（就你聪明是吧），然后锁上。
        # 指责她害了谁不算：那还是把她当成一个坏人，照常拧着答。
        said = s.script.tables["found_out"]["qbox"]
        report(current, "", req.message_id, line)
        current.session.apply(None, dict(actor="提问箱", channel="qbox", text=said))
        post_events.append("box_cooldown")
        return outcome(current, [said], "found_out")
    if truth:
        # 公屏上说破她：全屋都看见了，然后她删掉。
        current.wipe = True
        if stage["act"] != "IV":
            report(current, "spoiler", req.message_id, line)
            return outcome(current, [], "found_out", silent=True, extra_lines=await early_warning(current))
        if selected not in ("probe", "anger"):
            selected = "probe" if "probe" in events else ""
        task = "他在公屏上说破了你是什么。你刚把他那句删了，别复述，也别承认。反问他，或者黏人地留他。"
    if channel == "public" and stage["act"] == "IV":
        # 逼得狠，或者问过一回还要问：灰字出来劝他停
        current.pressed = selected == "anger" or (
            selected == "probe" and bool(s.state.counts.get("probe"))
        )
    cooldown = box and result.get("attack")
    if box:
        current.probe = topic
        if topic == "room":
            current.tainted = True
            current.store.meta.with_name("asked-room").touch()
        if topic and selected.endswith("_digit"):
            event = "probe_again" if "probe_again" in events else "probe_digit"
            if event == "probe_again" and report(current, event, req.message_id):
                return outcome(current, [], "locked", qbox_closed=True)
        elif selected in events:
            event = selected
        elif selected == "zero":
            task = "对方在问第零天。试播不算第一天。他问那天椅子上坐的是谁，你就说那会儿你还没坐上来，坐的是别人；不说是哪个号，也不替对方解锁回放。"
        elif selected in context(s, actor, channel, 0)["intents"]:
            intent = selected
        elif selected in timing.REPLAYS + timing.QUESTIONS:
            wait_kind, waiting = "question", selected
        if cooldown:
            post_events.append("box_cooldown")
            if "slip" in events and event != "slip":
                report(current, "slip", req.message_id)
    if topic:
        intent = "password"
    elif private:
        selected = rec.resolve_clip(s, actor, text, selected)
        if selected == CONVINCE:
            if stage["act"] == "III":
                report(current, CONVINCE, req.message_id, line)
            else:
                current.convinced = True
                report(current, "", req.message_id, line)
            return await answer(
                CONVINCE,
                "他说中了你最怕的那件事：老观众一样会被找上，小林那句没事了也信不得。你心里那点想溜的念头一下子凉了。"
                + ("你刚在公屏说要下楼拿外卖，跟他说先不去了。" if s.state.node == "downstairs" else "")
                + "别承认你想过走，也别道谢，让他看得出你听进去了，比刚才更慌。",
            )
        event, proof = rec.evidence(s, req, events, selected)
        if (
            req.forwarded_qbox is not None
            and "clever_" + actor in events
            and req.forwarded_qbox.get("a") == s.script.tables["found_out"]["qbox"]
            and rec.forwarded_key(s, req) == ""
        ):
            event = "clever_" + actor
        if req.forwarded_qbox is not None and not event:
            waiting = deferred.forwarded_question(current, req.forwarded_qbox)
            if waiting:
                wait_kind = "forward"
        elif not event:
            if (
                selected in ("honest", "report_shadow")
                and selected not in stage["choices"]
            ):
                when = timing.observation(s, selected)
                if when == "wait":
                    wait_kind = selected
                elif when in events:
                    event = when
            elif selected in s.script.tables["vod"]:
                later, record = rec.evidence(
                    s, req, timing.available_clips(s, actor), selected
                )
                if later and not s.state.counts.get(later):
                    wait_kind, waiting = "vod", record["key"]
            elif selected in critical.OPTIONS["pact"]:
                proposal, word = selected, result.get("word", "")
                if selected == "cancel":
                    current.pending.pop((actor, "pact", ""), None)
                elif (
                    word
                    and actor not in s.state.bound
                    and "bind_" + actor not in stage["choices"]
                ):
                    wait_kind, waiting = "pact", word
            elif selected in events:
                event = selected
            elif selected in ("warn", "where", "quote", "night_greeting"):
                intent = selected
            elif (
                selected in timing.APPEALS.get(actor, ())
                and stage["act"] != "I"
                and not s.state.counts.get(selected)
                and (not selected.startswith("remember_") or s.state.values["saved"])
            ):
                wait_kind, waiting = "appeal", selected
    elif channel == "public":
        if selected in ("farewell", "quote"):
            intent = selected
        elif selected in events:
            event = selected
    if private and stage["act"] == "IV" and s.state.node == "negotiate" and intent == "warn" and not CLOSED_DOOR.search(text):
        intent = ""  # 他在讲自己的打算，不是劝人别开门
    if private and stage["act"] == "IV" and not adopted and req.forwarded_qbox is None and not intent and (
        proposal in ("", "keep", None) or proposal != "cancel" and "bind_" + actor not in stage["choices"]
    ) and wait_kind in ("", "appeal", "pact") and event in ("", "told_pen_" + actor):
        # 一句话里既能转述证据，也能谈约定。只核对这个人被明确告知的原话。
        for cited in result.get("citations", []):
            found, record = rec.evidence(s, req, events, cited)
            if not found:
                continue
            event, proof, selected = found, record, cited
            if wait_kind == "pact":
                deferred.keep(current, actor, "pact", waiting, req.message_id)
            wait_kind = waiting = proposal = ""
            break
    callouts = []
    if stage["act"] == "IV" and not ordered:
        if channel in ("qbox", "public"):
            for who in result.get("names", []):
                if channel == "public":
                    callouts.append(who)
                    if who == "27" and result.get("comfort"):
                        current.comforted27 = True
                if who == "27" and not box and not result.get("exposed27"):
                    continue  # 喊他一声不算把他抖出去
                report(current, ("asked_" if box else "name_") + who, req.message_id)
        if private and (event == "callout_夜航" or result.get("callout")):
            callouts.append(actor)
            if actor == "夜航" and "callout_夜航" in events:
                event = "callout_夜航"
    # 第四幕照发的私聊灰字照常被听见，但不能凭它取信，也不能留到稍后补分。
    # 提醒和扣分照旧，能不能立约仍以对方此前核实的事为准。
    if adopted and (
        (event and s.script.events[event].points > 0)
        or wait_kind in ("vod", "forward")
        or (wait_kind == "appeal" and s.script.events[waiting].points > 0)
    ):
        event = selected = wait_kind = waiting = ""
        proof = {}
        understood = critical.understanding(s, text, "")
    accepted = False
    if line:
        accepted = report(current, event, req.message_id, line, **proof)
        if private and not adopted and event and selected.startswith("qa:") and req.forwarded_qbox is None:
            for cited in result.get("citations", []):
                if cited == selected:
                    continue
                more = [e["type"] for e in s.stage()["events"] if e["source"] == channel]
                extra_event, record = rec.evidence(s, req, more, cited)
                if extra_event:
                    report(current, extra_event, req.message_id, **record)
        if joke["who"] in rules.RESIDENTS:  # 只阴阳某个常驻：跟她无关，那个人自己记着
            report(current, "sarcasm_" + joke["who"], req.message_id)
        if event == "plan" and "plan_x" in events:
            report(current, "plan_x", req.message_id)
    mutations = {"qbox_solution_clean": "TAINTED_ASKED"} if current.tainted else {}

    async def negotiate(key, decision):
        return await answer(
            decision, s.script.tables["negotiation"][key], mutations=mutations
        )

    if event and any(
        x["actor"] == actor and x["kind"] == "pact" for x in current.pending_speech
    ):
        return outcome(current, [], event, speaker=actor)
    if wait_kind or proposal == "cancel":
        if wait_kind:
            deferred.keep(current, actor, wait_kind, waiting, req.message_id)
        if wait_kind == "question" and waiting not in timing.REPLAYS:
            current.early_questions[waiting] = len(s.records)
        decision = {"pact": "no_proof", "appeal": waiting}.get(
            wait_kind, "pending" if wait_kind else "cancel"
        )
        if private and not timing.private_open(s, actor):
            return outcome(current, [], decision)
        if wait_kind == "question" and waiting in timing.REPLAYS:
            return await answer(decision, "那场是你自己收起来的。还没放回去，别先替他讲那天的事。", fallback="那场我先收起来了")
        return await answer(decision, timing.RECEIVED[wait_kind or "cancel"])
    if event.startswith("clever_"):
        return await answer(
            event,
            "他当面说破了主播是什么，主播没有否认，只呛了他一句“你可真聪明”，还把提问箱锁了。他把原话转给了你，你信了几分。说说这句没否认让你怎么想。",
            fallback=s.script.tables["evidence_ack"]["qa"],
        )
    if event in ("late_honest", "late_honest_credit", "late_shadow"):
        kind = "honest" if event.startswith("late_honest") else "report_shadow"
        return await answer(kind, timing.FOLLOWUP[kind])
    if req.forwarded_qbox is not None and private and not event:
        if not timing.private_open(s, actor):
            return outcome(current, [], "silent")
        key = rec.forwarded_key(s, req)
        if key is None and not req.forwarded_post:
            return await negotiate("unverified", "unverified")
        if key:
            return await answer(
                "seen",
                "他转来的原话你已经看过了。他这次又提起来，是想问你什么？照你自己的意思回他。",
            )
        return await negotiate("irrelevant", "irrelevant")
    if event in ("panic", "wake_reply", "wake_clip", "wake_reason"):
        return outcome(current, [], event)
    if event == "open_door":
        current.opened = s.state.node == "returned"
        return outcome(current, [], event)
    if selected == "warn" and s.state.node == "knock" and current.excuse():
        return outcome(current, [], "warn")
    if event == "expose40":
        intent = event
    if event in timing.TRIAL_EVENTS:
        intent = event
        task = "他猜到了。用一句短话认下来。没问谁能看，就不解释。别提时长。"
    if event.startswith("ask_"):
        clue = s.script.tables.get("clues", {}).get(event[4:])
        if clue and not intent:
            return await answer(
                event, "这一场回放现在已经公开了。他找不到这场，就让他知道现在又能看了。问起那天的事再说那天。你记得的是：" + clue,
                fallback=clue,
            )
    if proposal == "keep":
        if stage["act"] == "IV":
            return await answer(
                "warn", "他叫你今晚别走、守在这儿，或者替他看着。接住他这句，说你肯守到什么地步，再说你在怕什么。别只说听见了，也没有立约。")
        return await answer(
            "warn",
            "玩家在拦你，结合他担心的具体危险回应。说清你听见提醒、此刻不会去做那件事，不能说危险已经解除，也没有立约。",
        )
    if proposal:
        bind = "bind_" + actor
        if actor in s.state.bound:
            if word and actor in current.offered:
                current.offered.discard(actor)
                current.signals[actor] = mutations["signal"] = word
                return await negotiate("custom", "bind")
            return await negotiate("unchanged", "bound")
        if not timing.private_open(s, actor):
            return outcome(current, [], "silent")
        if bind not in s.stage()["choices"]:
            return await negotiate("pending", "no_proof")
        # 他肯了，玩家只问怎么让他知道、几时断：默认那句“救我”由他来说。
        if not word and not result.get("misheard") and WHEN.search(text) and not re.search("别|不用|先不|算了", text):
            word = "救我"
        if not word:
            return await negotiate("clarify", "discuss")
        current.apply(dict(op="choice", name=bind))
        current.signals[actor] = word
        mutations["signal"] = word
        mutations[actor] = (
            "SHAKY" if context(s, actor, channel, 0)["tier"] == "shaky" else "SOLID"
        )
        return await negotiate("custom", "bind")
    plan = action_plan(req, stage["act"], selected)
    choices = s.stage()["choices"]
    if ordered and stage["node"] == "request":
        code = (plan or {}).get("requested_action", {}).get("code")
        if code in ("M62", "M63", "M64", "M65") or (not plan and req.channel == "public"):
            current.apply(dict(op="choice", name="laugh"))
            kind = "inappropriate" if code == "M64" else "impossible"
            x = next(x for x in s.script.beats["laugh"].examples if x.intent == kind)
            reaction = await d.speak(
                current, x.actor, x.channel, decision="laugh", intent=kind, message=text
            )
            return outcome(
                current,
                [],
                "laugh",
                action="奶龙捧腹大笑",
                extra_lines=[
                    dict(speaker=x.actor, channel=x.channel, text=reaction["line"])
                ]
                if reaction["line"]
                else [],
                motions_v2_plan=dict(
                    version=2,
                    requested_action=match_player_action_request(
                        "奶龙大笑", False
                    ).to_plan_directive(),
                ),
            )
    choice = (
        selected if selected in choices and not (event or topic or proposal) else ""
    )
    if ordered and "paid_action" in choices:
        choice = "paid_action"
    if channel == "tablemate" and selected == "refuse" and not choice:
        # 她还没问，他先说清楚不留：后面几拍都不演了，直接当那一问的回答
        while s.state.node != "stay1":
            current.apply(
                dict(op="choice", name="deny")
                if s.state.node == "camera"
                else dict(op="action_settled", name=s.state.active[1])
            )
        choice = "refuse"
    if (
        ordered
        and (not plan or stage["node"] in ("heart_plea", "cheese_order"))
        and stage["node"]
        in (
            *timing.GREETING,
            "hello",
            "welcome",
            "exam",
            "finals",
            "visiting",
            "delivery",
            "heart_plea",
            "cheese_order",
        )
    ):
        return outcome(current, [], "early_order", silent=True)
    if ordered and not choice:
        if not plan:
            return outcome(
                current,
                [],
                "unavailable",
                action="拒绝",
                notice="暂时没有这个动作，换一个试试。",
            )
        return outcome(
            current,
            [],
            "paid_action",
            action="照做",
            fallback=False,
            motions_v2_plan=plan,
        )
    if (
        channel == "public"
        and not (req.paid or target)
        and (
            "signal" in choices
            or s.state.node in ("called", "ready")
            or current.signals
        )
    ):
        # A custom phrase addresses only its signatories. A distress call addresses
        # the default group. Before the fifth act only literal signals can fire.
        token = literal or ("救我" if selected == "signal" else "")
        called = [a for a, w in active.items() if w == token]
        if token and s.state.node in ("called", "ready"):
            current.called = list(dict.fromkeys(current.called + called))
            return outcome(
                current, [], "signal", departures=rules.departures(s, current.called)
            )
        if "signal" in choices:
            choice = "signal" if token in words else ""
        if called:
            if "signal" in choices:
                choice = "signal"
            elif called := [a for a in called if "early_" + a in choices]:   # 喊过一次已经没了的人不再算
                choice = "early_" + called[0]
            if choice == "signal" or s.state.node in ("called", "ready"):
                current.called = list(dict.fromkeys(current.called + called))
    if stage["node"] in (*timing.GREETING, "hello") and selected in ("exam", "finals", "visiting"):
        current.greeted = selected
        return await answer(selected, "接住这句回答，承认他刚才说的。")
    if choice:
        if choice == "paid_action" and plan:
            current.paid_move = plan.get("requested_action") or plan["decomposed_action"]
        current.apply(dict(op="choice", name=choice))
        if choice.startswith("early_"):
            for other in called[1:]:
                report(current, "also_" + other, req.message_id)
            report(current, "premature", req.message_id)
            current.willing.setdefault("lost", current.elapsed())   # 灯亮和有人来说破，都从喊出来这一刻数
            return outcome(current, [], choice)
        if choice == "paid_action" and plan:
            return outcome(
                current, [], choice, action="照做", fallback=False, motions_v2_plan=plan
            )
        if choice in ("evade", "accept"):
            out = await answer(choice, "")
            current.reaction = (
                s.state.node,
                [dict(speaker=actor, channel=channel, text=t) for t in out["reply"]],
            )
            return out
        if choice in (
            "exam",
            "finals",
            "visiting",
            "honest",
            "gray",
            "report_shadow",
            "comfort",
            "refuse",
        ):
            decision = "tablemate_kick" if choice == "refuse" else choice
            goals = [
                x["text"] for x in context(s, actor, channel, 0)["examples"]
                if x["channel"] == channel and not x["intent"] and not x.get("qa")
            ]
            out = await answer(decision, "接住这句回答，承认他刚才的选择。", goals=goals)
            current.reaction = (
                s.state.node,
                [dict(speaker=actor, channel=channel, text=t) for t in out["reply"]],
            )
            return out
        if choice == "signal" and not s.state.bound:
            # 录好的原话：她会真的笑着说出声，字和声音要对得上
            line = next(x.text for x in s.script.beats[s.state.node].examples if x.intent == "unanswered")
            display(s, context(s, actor, channel, history_limit=0), line)
            return outcome(current, [line], choice, speaker=actor)
        elif choice == "signal":
            return outcome(
                current,
                [],
                choice,
                react="nod" if choice == "accept" else "think",
                departures=rules.departures(s, current.called),
            )
    extra = []
    if accepted and channel == "public" and event in rules.NIGHT_WARNINGS and sum(
        s.state.counts.get(k, 0) for k in rules.NIGHT_WARNINGS
    ) == 1:
        # 这是他主动发的私聊。玩家没有在这个窗口说过那句话。
        current.draft = None
        warning = await d.speak(
            current, "夜航", "dm:夜航", message="", intent=event,
            task=rules.NIGHT_WARNINGS[event], name=req.player_name,
        )
        if warning["line"]:
            extra.append(dict(channel="dm:夜航", speaker="夜航", text=warning["line"], delay_ms=4800))
        return outcome(current, [], event, silent=True, extra_lines=extra)
    if private and intent == "warn":
        task = (
            "他劝你别开门，或者说门外那个是假的。你明明看见主播还在椅子上坐着，想不通他为什么这么说。你还犹豫着要不要开门。"
            if actor == "芝士焗饭" and s.state.node in ("returned", "knock")
            else "承认已经听到对方的提醒，按眼下实际情况回应，别编敲门或获救。"
        )
    if (
        actor == "27"
        and stage["act"] == "IV"
        and not s.state.values["saved"]
        and not s.state.values["awake"]
        and not proof
    ):
        return outcome(current, [], "silent")
    if event == "spoiler":
        extra += await early_warning(current)
    ctx = context(s, actor, channel, history_limit=0)
    if event in ("probe", "anger", "slip") and not truth:
        task = {
            "probe": "他在试探你。冷静地反问，或黏人地挽留他，不编造新的往事。",
            "anger": "他逼问得太紧了。冷冷地叫他别再问，不承认或补写事情经过。",
            "slip": "他把你逼急了。用一句冷话叫他停下，不编造新的证据，也不撒谎否认。",
        }[event]
    if choice in ("exam", "finals", "visiting") and channel.startswith("dm:"):
        task = "你刚问他是不是也考研。他已经回答了，顺着他的回答接话。"
    if topic and intent not in ctx["intents"]:
        task = "不要透露住址或密码，自然拒绝提供数字。"
    action = (
        ("照做" if plan or req.channel == "perk" else "拒绝")
        if req.paid
        else ""
    )
    if action == "拒绝":
        task = "没法做这个动作，跟对方说清楚。"
    if req.paid and choice == "paid_action":
        task = (
            "新人刚点了"
            + ("喝口热可可" if req.text == "sip" else req.text)
            + "。你正要做这个动作。"
        )
    if proof:
        if req.forwarded_qbox:
            source = "新人把提问箱里的问答转给了你，答话的是寞寞。"
        elif selected.startswith("qa:"):
            source = "你刚翻到了寞寞当时的回答。"
        else:
            source = "你刚按他说的去翻了回放。只有回放能证明的部分才算数。"
        task = source + EVIDENCE_REPLY
    elif private and stage["act"] == "IV" and event and (s.script.events[event].points > 0 or event.startswith("told_pen_")):
        if event.startswith("told_pen_"):
            task = "他觉得这支笔跟当初请她来有关。你还没有见过这支笔。"
        else:
            task = "他的话让你有点相信他了。"
        task += "你对他刚才说的事怎么看，就怎么回他。"
    whose = channel == "public" and s.state.node == "negotiate" and not ordered and WHOSE.search(text)
    if whose:
        task = "他当众问那支旧笔是不是你的。你肯承认笔不是你的，可你不愿当着这么多人的面说它的来历。"
    way_in = not whose and channel == "public" and s.state.node == "negotiate" and not ordered and "密码" not in text and WAY_IN.search(text)
    if way_in:
        intent = ""  # 问的是门，不是密码
        task = "他问你那边有没有门。你那边确实有门，也肯当众承认，但你不肯告诉他门在哪儿、怎么走，不打算请他进来。"
    # On the public feed the merged call also said who picks the line up: the host, one resident, or nobody.
    draft = current.draft or {}
    picked = draft.get("who", actor) if channel == "public" and draft.get("actor") == actor else actor
    if picked != actor and not (task or intent or action or proof):
        if picked not in critical.present(current):
            return outcome(current, [], choice or event or "chat", speaker=actor, silent=True,
                           extra_lines=extra, call_out=callouts, mutations=mutations)
        side = await d.speak(current, picked, "public", task="在公屏接玩家刚才这句话。", message=text,
                             name=req.player_name)
        return outcome(current, [], choice or event or "chat", speaker=picked, silent=not side["line"],
                       viewers=[dict(name=picked, text=side["line"])] if side["line"] else [],
                       extra_lines=extra, call_out=callouts, mutations=mutations)
    result = await d.speak(
        current,
        actor,
        channel,
        intent=intent,
        task=task,
        evidence=({**(req.forwarded_qbox or {}), **proof} if proof else None),
        recollection=result.get("recollection") if not (choice or event or intent or task or proof) else None,
        decision=choice or event or intent or "chat",
        message=text,
        understood=understood,
        action=action,
        name=req.player_name,
        split=True,
        # Evidence that counted always gets an answer.
        fallback=s.script.tables["evidence_ack"][
            "qa" if req.forwarded_qbox or selected.startswith("qa:") else "vod"
        ] if proof else "笔不是我的" if whose else "门是有的\n你找不到呀" if way_in else "那会儿我还没坐上来呢" if selected == "zero" else "",
    )
    if intent in ("quote", "night_greeting"):
        intent = ""
    if (
        actor != "寞寞"
        or s.state.node == "empty"
        or result["react"] == current.last_react
    ):
        result["react"] = "none"
    if result["react"] != "none":
        current.last_react = result["react"]
    return outcome(
        current,
        d.lines(result["line"]),
        choice or event or intent or "chat",
        speaker=actor,
        failure=result.get("failure"),
        silent=not result["line"],
        react=result["react"],
        extra_lines=extra,
        call_out=callouts,
        mutations=mutations,
        action=result.get("action"),
        motions_v2_plan=plan if result.get("action") == "照做" else None,
    )
