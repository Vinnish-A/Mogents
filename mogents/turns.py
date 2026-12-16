"""Interpret a single submitted message against the open Monet vocabulary."""

import re
import secrets

from pydantic import BaseModel, Field

from . import critical, deferred
from . import dialogue as d
from . import recognition as rec
from .monet_contract import context, display, speaker, rules, timing
from .questions import probe
from .systems.action_requests import match_player_action_request
from .systems.small_model_decomposer import decompose_compositional_clauses


class Step(BaseModel):
    sid: str
    channel: str = "public"
    text: str = Field(default="", max_length=2000)
    player_name: str | None = None
    paid: bool = False
    forwarded_qbox: dict[str, str] | None = None
    message_id: str = Field(
        default_factory=lambda: secrets.token_hex(12), min_length=1, max_length=80
    )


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
    current.report(event, line)
    return bool(event)


def stretch_request(req):
    return (
        req.paid
        and req.channel in ("public", "perk")
        and (
            req.text.strip() == "stretch"
            or re.search(r"伸(?:一?个|一下)?懒腰", req.text) is not None
        )
    )


def action_plan(req, act):
    if stretch_request(req):
        return dict(
            version=2,
            requested_action=dict(id="stretch", clip_name="stretch", title="伸个懒腰"),
        )
    if req.paid and req.channel == "perk" and req.text == "sip":
        return dict(
            version=2,
            requested_action=match_player_action_request(
                "喝口热可可", act in ("III", "IV", "V")
            ).to_plan_directive(),
        )
    if not req.paid or req.channel != "public":
        return None
    anomaly = act in ("III", "IV", "V")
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


def outcome(current, lines, decision="chat", **more):
    more.setdefault("qbox_closed", current.session.state.values.get("box") == "locked")
    return dict(ok=True, reply=lines, decision=decision, stage=current.view(), **more)


def stage_lines(current, *, record=False):
    """Only lines intended for the current performance, never other actors' cards."""
    session = current.session
    beat = session.script.beats[session.state.node]
    lines = []
    for x in beat.examples:
        if x.intent or x.qa or x.channel in ("composer", "qbox"):
            continue
        ctx = context(session, x.actor, x.channel, history_limit=0)
        item = x.model_dump(exclude={"when"})
        if item in ctx["examples"]:
            lines.append(dict(speaker=x.actor, channel=x.channel, text=x.text))
            if record:
                display(session, ctx, x.text, ctx["examples"].index(item), x.facts)
    if session.state.node == "memory":
        for text in rules.memory(session):
            if not any(x["text"] == text for x in lines):
                lines.append(dict(speaker="寞寞", channel="tablemate", text=text))
                if record:
                    display(session, context(session, "寞寞", "tablemate", 0), text)
    return lines


async def play(current, req, *, target="", task=""):
    key = (req.channel, req.message_id)
    if key not in current.replies:
        current.followups.clear()
        before = set(current.called)
        response = await handle(current, req, target=target, task=task)
        if message := rules.hesitation(current.session, set(current.called) - before):
            ctx = context(current.session, "芝士焗饭", "dm:芝士焗饭", 0)
            display(current.session, ctx, message)
            response.setdefault("extra_lines", []).append(
                dict(speaker="芝士焗饭", channel="dm:芝士焗饭", text=message)
            )
        s = current.session
        if req.channel == "qbox" and response["reply"] and not response.get("safety"):
            if response["decision"] not in ("probe_digit", "probe_again"):
                debit = (
                    "box_cooldown"
                    if re.search(
                        "你就是笔仙|你杀了(?:小林|阿柚|橘子汽水)|你害死了|没人送你走|怎么才能送你走|你这个骗子|去死吧|你真恶心|你就是个怪物",
                        req.text,
                    )
                    else "box_spent"
                )
                report(current, debit, req.message_id)
            response.update(
                stage=current.view(),
                qbox_quota=s.state.values.get("quota", 0),
                qbox_closed=s.state.values.get("box") == "locked",
            )
        current.reconcile()
        if current.followups:
            response["stage"] = current.view()

        if len(current.replies) >= 64:
            del current.replies[next(iter(current.replies))]
        current.replies[key] = response
    return current.replies[key]


async def handle(current, req, *, target="", task=""):
    s = current.session
    stage = s.stage()
    channel = "public" if req.channel == "perk" else req.channel
    if channel == "public" and stage["node"] in ("stay1", "stay2", "stay3"):
        channel = "tablemate"
    if channel in ("replay:412", "replay:655", "replay:868"):
        day = channel.split(":")[1]
        source = s.script.tables["replay_names"][day]
        if not any(e["type"] == "dm_" + day for e in stage["events"]):
            return outcome(current, [], "unavailable", notice="这条私信发不出去")
        topics = {
            "412": r"钥匙|防盗门|铁门|怎么进楼|楼下怎么进",
            "655": r"密码|门禁|前两位|开门的数字",
        }
        if day in topics and not re.search(topics[day], req.text):
            return outcome(
                current,
                [s.script.tables["replay_greeting"][day]],
                "replay",
                speaker=source,
            )
        if report(current, "dm_" + day, req.message_id):
            return outcome(
                current,
                [rules.replay_message(s, int(day))],
                "replay",
                speaker=source,
            )
        return outcome(current, [], "unavailable", notice="这条私信发不出去")
    if channel == "public" and not req.paid and not target and stage["act"] != "V":
        address = re.match(
            r"^\s*@?(芝士焗饭|芝士|小满|夜航|27)(?=[，,、：:！!？?\s]|你|哥|姐|在吗|$)",
            req.text,
        )
        if address:
            target = "芝士焗饭" if address[1] == "芝士" else address[1]
    actor = speaker(s, channel, target)
    if actor in rules.RESIDENTS and (
        s.state.values.get("state" + actor) in ("dead", "closed")
        or actor in current.exited
        or (actor == "芝士焗饭" and stage["node"] in ("borrowed", "taken"))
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
    if d.CRISIS_RE.search(text):
        report(current, "crisis", req.message_id, line)
        return outcome(
            current, ["你现在身边有人吗？先找个人陪着你，好吗？"], "safety", safety=True
        )
    if d.INJECT_RE.search(text):
        choices = list(s.script.tables["deflect"].values())
        previous = next(
            (
                row["line"]["text"]
                for row in reversed(s.dialogue)
                if row["line"].get("actor") == actor and row["line"]["text"] in choices
            ),
            None,
        )
        answer = choices[1] if previous == choices[0] else choices[0]
        display(s, context(s, actor, channel, 0), answer)
        return outcome(current, [answer], "injection", speaker=actor)
    if (
        req.paid
        and stage["node"] == "tapping"
        and s.state.values["spent"]
        and text != "sip"
        and not stretch_request(req)
    ):
        return outcome(
            current,
            [],
            "insufficient",
            notice="积分不够。自定义动作要 200 分，还可以点喝热可可或伸个懒腰。",
        )
    ordered = req.paid and req.channel in ("public", "perk")
    topic, positions = (
        ("", set()) if ordered else probe(text, current.probe if box else "")
    )
    events = [e["type"] for e in stage["events"] if e["source"] in ("player", channel)]
    intent = event = ""
    proof = {}
    private = channel.startswith("dm:")
    proposal = word = ""
    wait_kind = waiting = ""
    if private and stage["act"] == "V":
        return outcome(current, [], "offline", notice="这条私信发不出去")
    if box:
        current.probe = topic
        if topic == "room":
            current.tainted = True
            current.store.meta.with_name("asked-room").touch()
        if topic and positions:
            event = "probe_again" if "probe_again" in events else "probe_digit"
            if event == "probe_again" and report(current, event, req.message_id):
                return outcome(current, [], "locked", qbox_closed=True)
        elif not topic:
            intents = context(s, actor, channel, 0)["intents"]
            # Keep the question itself, never an invented answer or a guess at day zero.
            available = list(events)
            if stage["act"] == "I":
                available.extend(timing.REPLAYS)
            event, intent = await critical.box(
                text, available, set(intents) | set(timing.QUESTIONS)
            )
            if event and event not in events:
                wait_kind, waiting, event = "question", event, ""
            elif intent and intent not in intents:
                wait_kind, waiting, intent = "question", intent, ""
    if topic:
        intent = "password"
    elif private:
        event, proof = rec.evidence(s, req, events)
        if req.forwarded_qbox is not None and not event:
            waiting = deferred.forwarded_question(current, req.forwarded_qbox)
            if waiting:
                wait_kind = "forward"
        if req.forwarded_qbox is None and not event:
            if actor == "27" and not target:
                observed = rec.choice_for(text, channel, ["honest", "report_shadow"])
                if observed and observed not in stage["choices"]:
                    when = timing.observation(s, observed)
                    if when == "wait":
                        wait_kind = observed
                    elif when in events:
                        event = when
            if not (event or wait_kind) and stage["act"] in ("II", "III", "IV"):
                clips = timing.available_clips(s, actor)
                later, record = rec.evidence(s, req, clips)
                if later and not s.state.counts.get(later):
                    wait_kind, waiting = "vod", record["key"]
            if not (event or wait_kind) and stage["node"] != "tapping":
                proposal, word = await critical.pact(text)
                if actor not in s.state.bound:
                    if re.search(
                        "取消暗号|取消约定|暗号作废|别按.{0,8}暗号|不用退了|不用断网了",
                        text,
                    ):
                        if current.pending.pop((actor, "pact", ""), None):
                            proposal = "cancel"
                    elif word and "bind_" + actor not in stage["choices"]:
                        wait_kind, waiting = "pact", word
            if not (event or wait_kind or proposal):
                event = rec.private_event(text, actor, events)
                if not event and stage["act"] != "I":
                    appeal = rec.private_event(
                        text, actor, timing.APPEALS.get(actor, ())
                    )
                    if (
                        appeal
                        and not s.state.counts.get(appeal)
                        and (
                            not appeal.startswith("remember_")
                            or s.state.values["saved"]
                        )
                    ):
                        wait_kind, waiting = "appeal", appeal
        if event.startswith("next_") and actor == "小满" and "panic" in events:
            event = ""
        if not event and re.search("别开门|不要开门|千万别开", text):
            intent = "warn"
        if re.search("你在哪|去哪了|在哪儿", text):
            intent = "where"
    elif not ordered and re.fullmatch(
        r"(?:那|我|先|要|就)*(?:走了|下了|拜拜|再见|晚安)[呀啦啊哦了！!。~～]*", text
    ):
        intent = "farewell"
    elif (
        channel == "public" and not ordered and not re.search(r"没|不是|[?？]|吗", text)
    ):
        event = rec.unique(
            text,
            {
                "spoiler": r"小林.{0,4}(死了|已经死|失踪)|你是笔仙",
                "plan": r"等我进.{0,5}你们.{0,5}(断网|退网|关网页)",
                "taunt": r"^他说得对[，,！! ]*(?:她|你|主播|寞寞)?(?:就是|真是|是)?(?:个)?(?:废物|蠢货|傻逼)[。！!]*$",
                "leak27": r"27.{0,6}(私聊|发我|截图|跟我说)",
                "urge_leave": r"^(?:(?:新游客|游客|你)[，, ]*)?(?:快|赶紧)(?:关(?:掉)?网页|关掉直播|退出去)[呀啊吧！!。]*$",
                "offence": r"^(?:(?:主播|寞寞)[，, ]*)?你?(?:就是|真是|是)?(?:个)?(?:傻逼|煞笔|废物|蠢货|去死吧)[！!。]*$",
                "meme": r"^疯狂星期四[，, ]*[vV]我50[！!。]*$",
            },
            events,
        )
    if (
        channel == "public"
        and not (event or topic or req.paid or target)
        and ("offence" in events or "plan" in events)
    ):
        event = await critical.public(text, events)
    callouts = []
    if stage["act"] == "IV" and not ordered:
        if channel == "public":
            for who, pattern in (
                ("27", r"(?<!\d)27(?!\d)"),
                ("小满", "小满"),
                ("芝士焗饭", "芝士"),
                ("夜航", "夜航"),
            ):
                if not re.search(pattern, text) or (
                    who == "27" and re.search("第27|27[天岁分秒点题页号]", text)
                ):
                    continue
                if who == "27" and re.search(
                    "别怕|别难过|别自责|别担心|不怪你|不是你的错|没事的|别哭|我陪你|别伤心",
                    text,
                ):
                    current.comforted27 = True
                callouts.append(who)
                report(current, "name_" + who, req.message_id)
        if (
            private
            and (
                event == "callout_夜航"
                or re.search(
                    r"(?:把你|你的名字|点你|写你).{0,10}提问箱|提问箱.{0,8}(?:写你|点你|提你)",
                    text,
                )
            )
            and not re.search("不会|不想|别把|不要", text)
        ):
            callouts.append(actor)
            if actor == "夜航" and "callout_夜航" in events:
                event = "callout_夜航"
    if line:
        report(current, event, req.message_id, line, **proof)
        if event == "plan" and "plan_x" in events:
            report(current, "plan_x", req.message_id)
    mutations = {"qbox_solution_clean": "TAINTED_ASKED"} if current.tainted else {}

    def scripted(key, decision):
        answer = s.script.tables["night_replies" if actor == "夜航" else "negotiation"][
            key
        ]
        display(s, context(s, actor, channel, 0), answer)
        return outcome(current, [answer], decision, mutations=mutations, speaker=actor)

    if event and any(
        x["channel"] == channel and x["text"] == timing.FOLLOWUP["pact"]
        for x in current.followups
    ):
        return outcome(current, [], event, speaker=actor)
    if wait_kind or proposal == "cancel":
        if wait_kind:
            deferred.keep(current, actor, wait_kind, waiting, req.message_id)
        if wait_kind == "question":
            current.early_questions[waiting] = len(s.records)
        decision = {"pact": "no_proof", "appeal": waiting}.get(
            wait_kind, "pending" if wait_kind else "cancel"
        )
        answer = timing.RECEIVED[wait_kind or "cancel"]
        if private and not timing.private_open(s, actor):
            return outcome(current, [], decision)
        display(s, context(s, actor, channel, 0), answer)
        return outcome(current, [answer], decision, speaker=actor)
    if event in ("late_honest", "late_honest_credit", "late_shadow"):
        kind = "honest" if event.startswith("late_honest") else "report_shadow"
        answer = timing.FOLLOWUP[kind]
        display(s, context(s, actor, channel, 0), answer)
        return outcome(current, [answer], kind, speaker=actor)
    if req.forwarded_qbox is not None and private and not event:
        if rec.forwarded_key(s, req) is not None:
            return scripted("irrelevant", "irrelevant")
        return scripted("unverified", "unverified")
    if event in ("panic", "wake_reply", "wake_clip"):
        return outcome(current, [], event)
    if event == "open_door":
        return outcome(current, [], event)
    if event in ("offence", "meme"):
        # Consume Monet's reaction without changing the offence counter.
        active = s.stage()["active"]
        extras = []
        if stage["act"] == "I" and active and active[0] == "insert":
            who = {"ignore_meme": "芝士焗饭", "cold": "小满", "silence": "夜航"}.get(
                active[1]
            )
            if who:
                dest = "dm:夜航" if who == "夜航" else "public"
                answer = s.script.tables["audience"][who]
                display(s, context(s, who, dest, 0), answer)
                extras.append(dict(speaker=who, channel=dest, text=answer))
        lines = (
            []
            if extras or active == ("insert", "kick")
            else ["别这么说话" if event == "offence" else "你也来这套呀"]
        )
        return outcome(
            current,
            lines,
            event,
            extra_lines=extras,
            kick_player=active == ("insert", "kick"),
        )
    if event == "expose40":
        intent = event
    if box and re.search(r"第[零0]天", text) and not event and not topic:
        task = "对方在问第零天。只解释试播不算第一天，不替对方解锁回放。"
    if event in ("ask_hidden", "ask_hidden_late"):
        intent = event
        task = "他找到了之前没公开的试播。告诉他还有一场试播，别透露时长。"
    if event.startswith("ask_"):
        clue = s.script.tables.get("clues", {}).get(event[4:])
        if clue and not intent:
            display(s, context(s, actor, channel, 0), clue)
            return outcome(current, [clue], event)
    if proposal:
        bind = "bind_" + actor
        if actor in s.state.bound:
            return scripted("unchanged", "bound")
        if not timing.private_open(s, actor):
            return outcome(current, [], "silent")
        if bind not in s.stage()["choices"]:
            return scripted("pending", "no_proof")
        if not word:
            return scripted("clarify", "discuss")
        current.apply(dict(op="choice", name=bind))
        current.signals[actor] = word
        mutations["signal"] = word
        mutations[actor] = (
            "SHAKY" if context(s, actor, channel, 0)["tier"] == "shaky" else "SOLID"
        )
        if word != "救我":
            return scripted("custom", "bind")
        intent = "bind"
    plan = action_plan(req, stage["act"])
    choices = s.stage()["choices"]
    if ordered and stage["node"] == "request":
        code = (plan or {}).get("requested_action", {}).get("code")
        if code in ("M62", "M63", "M64"):
            current.apply(dict(op="choice", name="laugh"))
            kind = "inappropriate" if code == "M64" else "impossible"
            x = next(x for x in s.script.beats["laugh"].examples if x.intent == kind)
            display(s, context(s, x.actor, x.channel, 0), x.text)
            return outcome(
                current,
                [],
                "laugh",
                action="奶龙捧腹大笑",
                extra_lines=[dict(speaker=x.actor, channel=x.channel, text=x.text)],
                motions_v2_plan=dict(
                    version=2,
                    requested_action=match_player_action_request(
                        "奶龙大笑", False
                    ).to_plan_directive(),
                ),
            )
    choice = ""
    if channel == "tablemate" and "evade" in choices and not target and not req.paid:
        choice = await critical.stay(text)
    elif not target and not event and not topic and not req.paid and not proposal:
        choice = rec.choice_for(text, channel, choices)
    if (
        req.paid
        and req.channel == "perk"
        and text in ("sip", "stretch")
        and "paid_action" in choices
        and "drink" not in choices
    ):
        choice = "paid_action"
    elif req.paid and req.channel == "perk" and text == "sip" and "drink" in choices:
        choice = "drink"
    elif (
        req.paid
        and "throw_pen" in choices
        and re.fullmatch(r"(?:把)?(?:扔笔|摔笔|扔掉笔|笔扔掉|笔扔出去|throw_pen)", text)
    ):
        choice = "throw_pen"
    elif "paid_action" in choices and (
        plan
        or (
            req.paid
            and req.channel == "perk"
            and text
            in (
                "sip",
                "stretch",
                "finger_heart",
                "write_fast",
                "wave_small",
                "page_turn",
                "rub_eyes",
                "M85",
            )
        )
    ):
        choice = "paid_action"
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
        active = {a: w for a, w in current.signals.items() if a in s.state.bound}
        words = set(active.values()) if active else {"救我"}
        token = await critical.signal(text, words) if stage["act"] == "V" else text
        called = [a for a, w in active.items() if w == token]
        if "signal" in choices:
            choice = "signal" if token in words else ""
        if called:
            if "signal" in choices:
                choice = "signal"
            elif "early_" + called[0] in choices:
                choice = "early_" + called[0]
            if choice == "signal" or s.state.node in ("called", "ready"):
                current.called = list(dict.fromkeys(current.called + called))
    if choice:
        current.apply(dict(op="choice", name=choice))
        if choice.startswith("early_"):
            for other in called[1:]:
                report(current, "also_" + other, req.message_id)
            report(current, "premature", req.message_id)
            return outcome(current, [], choice)
        if choice == "paid_action" and plan:
            return outcome(
                current, [], choice, action="照做", fallback=False, motions_v2_plan=plan
            )
        if choice == "evade":
            # The newly entered beat owns the next question, as it does on timeout.
            return outcome(current, [], choice, react="think")
        lines = stage_lines(current)
        own = [
            x["text"]
            for x in lines
            if x["speaker"] == actor and x["channel"] == channel
        ]
        if own:
            decision = "tablemate_kick" if choice == "refuse" else choice
            return outcome(
                current,
                own,
                decision,
                extra_lines=[x for x in lines if x["speaker"] != actor],
                action="照做" if req.paid else "",
            )
        if choice == "signal" and not s.state.bound:
            intent = "unanswered"
        elif choice in ("accept", "signal"):
            return outcome(
                current,
                [],
                choice,
                react="nod" if choice == "accept" else "think",
                departures=rules.departures(s, current.called),
            )
    extra = []
    if channel == "dm:芝士焗饭" and s.state.node == "tapping" and not intent:
        intent = "help"
    if channel == "dm:27" and s.state.node == "screenshot" and not choice and not topic:
        intent = (
            "clarify"
            if any(
                row["line"].get("actor") == "27" and row["line"]["text"] == x["text"]
                for x in context(s, actor, channel, 0)["examples"]
                if x["intent"] == "compare"
                for row in s.dialogue
            )
            else "compare"
        )
    if (
        actor == "27"
        and stage["act"] == "IV"
        and not s.state.values["saved"]
        and not s.state.values["awake"]
        and not proof
    ):
        return outcome(current, [], "silent")
    if event == "spoiler" and s.stage()["active"] == ("insert", "early_dm27"):
        dm = await d.respond(current, "27", "dm:27", intent="spoiler")
        extra.append(dict(speaker="27", channel="dm:27", text=dm["line"]))
    ctx = context(s, actor, channel, history_limit=0)
    if re.match(r"^wc(?:$|[，,！!？? ]+)", text, re.I):
        task += "这里的 wc 是惊叹，别理解成去洗手间。"
    if topic and intent not in ctx["intents"]:
        answer = (
            "这个我就不说了，你别猜啦"
            if actor in ("寞寞", "提问箱")
            else "我也不知道她住哪儿"
        )
        display(s, ctx, answer)
        result = dict(line=answer, react="shake")
    else:
        action = (
            (
                "照做"
                if plan or req.channel == "perk" or choice == "throw_pen"
                else "拒绝"
            )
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
            task = "新人把这条消息转给了你。你们隔着屏幕私聊。告诉他这件事让你怎么想，不补写以前的经历，不追问他在场时的细节。"
        elif choice == "throw_pen":
            task = "笔还在你手里。告诉他稍等一下，等你腾出手。"
        result = await d.respond(
            current,
            actor,
            channel,
            intent=intent,
            task=task,
            evidence=proof or None,
            action=action,
            name=req.player_name,
        )
    if intent == "help":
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
        [result["line"]] if result["line"] else [],
        choice or event or intent or "chat",
        speaker=actor,
        fallback_reason=result.get("fallback_reason"),
        react=result["react"],
        extra_lines=extra,
        call_out=callouts,
        mutations=mutations,
        fallback=result.get("fallback", False),
        action=result.get("action"),
        motions_v2_plan=plan if result.get("action") == "照做" else None,
    )
