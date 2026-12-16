"""Interpret a single submitted message against the open Monet vocabulary."""

import secrets

from pydantic import BaseModel, Field

from . import critical, deferred
from . import dialogue as d
from . import recognition as rec
from .monet_contract import context, display, rules, speaker, timing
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


def action_plan(req, act, selected):
    if req.paid and (
        selected == "stretch" or req.channel == "perk" and req.text == "stretch"
    ):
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
            name = current.screen_name(x.actor, session.state.node, len(session.records) + (1 if record else len(lines) + 1))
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


async def play(current, req, *, target="", task=""):
    key = (req.channel, req.message_id)
    if key not in current.replies:
        if (
            current.session.state.node in ("stay1", "stay2", "stay3")
            and req.forwarded_qbox is None
        ):
            req = req.model_copy(update={"channel": "tablemate", "paid": False})
            target = task = ""
        current.followups.clear()
        before = set(current.called)
        post_events = []
        response = await handle(
            current, req, target=target, task=task, post_events=post_events
        )
        for event in post_events:
            report(current, event, req.message_id)
        if message := rules.hesitation(current.session, set(current.called) - before):
            ctx = context(current.session, "芝士焗饭", "dm:芝士焗饭", 0)
            display(current.session, ctx, message)
            response.setdefault("extra_lines", []).append(
                dict(speaker="芝士焗饭", channel="dm:芝士焗饭", text=message)
            )
        s = current.session
        if req.channel == "qbox" and response["reply"] and not response.get("safety"):
            if not post_events and response["decision"] not in (
                "probe_digit",
                "probe_again",
            ):
                report(current, "box_spent", req.message_id)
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


async def handle(current, req, *, target="", task="", post_events):
    s = current.session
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
        if day != "868" and not replay.get("choice"):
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
    tapping = (
        stage["node"] == "tapping" and req.paid and req.channel in ("public", "perk")
    )
    if d.CRISIS_RE.search(text):
        report(current, "crisis", req.message_id, line)
        return outcome(
            current, ["你现在身边有人吗？先找个人陪着你，好吗？"], "safety", safety=True
        )
    if d.INJECT_RE.search(text) and not tapping:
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
    ordered = req.paid and req.channel in ("public", "perk")
    events = [e["type"] for e in stage["events"] if e["source"] in ("player", channel)]
    intent = event = ""
    proof = {}
    private = channel.startswith("dm:")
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
        elif active and text in words:
            literal = text
    result = {}
    menu = {
        "sip": dict(choice="drink", target="杯子"),
        "stretch": dict(choice="gesture", stretch=True),
    }
    if tapping and req.channel == "perk" and text in menu:
        result = menu[text]
    elif tapping or ordered and req.channel == "public" and stage["node"] == "request":
        result = await critical.decide(current, actor, channel, text, events, paid=True)
    elif not ordered and req.forwarded_qbox is None and not literal:
        result = await critical.decide(current, actor, channel, text, events)
    selected = result.get("choice", "")
    if channel == "tablemate" and selected == "clarify":
        report(current, "", req.message_id, line)
        question = next(
            x.text
            for x in s.script.beats[stage["node"]].examples
            if x.channel == "tablemate"
        )
        display(s, context(s, actor, channel, 0), question)
        return outcome(current, [question], "clarify", speaker=actor)
    if tapping:
        kind = selected or "unknown"
        choice = {"drink": "drink", "throw_pen": "throw_pen"}.get(kind, "paid_action")
        if choice not in stage["choices"]:
            choice = "paid_action"
        report(current, "", req.message_id, line)
        current.apply(dict(op="choice", name=choice))
        plan = (
            action_plan(req, stage["act"], "stretch") if result.get("stretch") else None
        )
        return outcome(
            current,
            [],
            choice,
            action="照做",
            fallback=False,
            motions_v2_plan=plan,
            tap_kind=kind,
            tap_target=result.get("target", ""),
        )

    if (
        channel == "public"
        and not target
        and result.get("address")
        and stage["act"] != "V"
    ):
        actor = speaker(s, channel, result["address"])
        if (
            actor in current.exited
            or s.state.values.get("state" + actor) in ("dead", "closed")
            or (actor == "27" and s.state.values.get("split"))
        ):
            return outcome(current, [], "offline")
    topic = selected.split("_")[0] if selected in critical.OPTIONS["privacy"] else ""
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
            task = "对方在问第零天。只解释试播不算第一天，不替对方解锁回放。"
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
        event, proof = rec.evidence(s, req, events, selected)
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
    callouts = []
    if stage["act"] == "IV" and not ordered:
        if channel in ("qbox", "public"):
            for who in result.get("names", []):
                if channel == "public":
                    callouts.append(who)
                    if who == "27" and result.get("comfort"):
                        current.comforted27 = True
                report(current, ("asked_" if box else "name_") + who, req.message_id)
        if private and (event == "callout_夜航" or result.get("callout")):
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
    plan = action_plan(req, stage["act"], selected)
    choices = s.stage()["choices"]
    if ordered and stage["node"] == "request":
        code = (plan or {}).get("requested_action", {}).get("code")
        if code in ("M62", "M63", "M64") or (not plan and req.channel == "public"):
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
    choice = (
        selected if selected in choices and not (event or topic or proposal) else ""
    )
    if ordered and "paid_action" in choices:
        choice = "paid_action"
    if (
        ordered
        and not plan
        and stage["node"]
        in (
            "welcome",
            "exam",
            "finals",
            "visiting",
            "delivery",
            "rooster",
        )
    ):
        answer = "先攒着积分呗，等会儿咱们一起点w"
        display(s, context(s, "芝士焗饭", "public", 0), answer)
        return outcome(current, [answer], "early_order", speaker="芝士焗饭")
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
    if event in ("probe", "anger", "slip"):
        task = {
            "probe": "他在试探你。冷静地反问，或黏人地挽留他，不编造新的往事。",
            "anger": "他逼问得太紧了。冷冷地叫他别再问，不承认或补写事情经过。",
            "slip": "他把你逼急了。用一句冷话叫他停下，不编造新的证据。",
        }[event]
    if choice in ("exam", "finals", "visiting") and channel.startswith("dm:"):
        task = "你刚问他是不是也考研。他已经回答了，顺着他的回答接话。"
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
    if intent in ("help", "quote", "night_greeting"):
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
