"""Retain typed observations, not executable commands or a second copy of the chat."""

from .monet_contract import context, display, timing


def keep(room, actor, kind, value, message_id):
    # One current proposal per recipient. Clips are distinct facts.
    key = (
        actor,
        kind,
        value if kind in ("vod", "question", "forward", "appeal") else "",
    )
    room.pending[key] = dict(actor=actor, kind=kind, value=value, message_id=message_id)


def notify(room, actor, text):
    channel = "qbox" if actor == "提问箱" else "dm:" + actor
    display(room.session, context(room.session, actor, channel, 0), text)
    room.followups.append(
        dict(speaker=actor, channel=channel, text=text, at=len(room.session.records))
    )


def resolve(room):
    s = room.session
    if not room.pending:
        return
    if s.stage()["act"] == "V":
        room.pending.clear()
        return
    if s.state.away or (s.state.active and s.state.active[0] == "crisis"):
        return
    # A proof may enable an earlier appeal, which may in turn enable a pact.
    # Every successful pass consumes at least one pending item.
    while room.pending:
        start = len(room.pending)
        for key, item in list(room.pending.items()):
            actor = item["actor"]
            if timing.closed(s, actor):
                del room.pending[key]
                continue
            if activate(room, **item):
                del room.pending[key]
        if len(room.pending) == start:
            break


def activate(room, actor, kind, value, message_id):
    s = room.session
    stage = s.stage()
    options = {e["type"]: e["source"] for e in stage["events"]}

    def report(event, **proof):
        s.report(
            dict(
                type=event,
                source=options[event],
                origin="prior/" + message_id,
                message_id=message_id,
                confidence=1,
                **proof,
            )
        )

    if kind == "question":
        if value in timing.REPLAYS:
            if s.state.values["v" + value[4:]]:
                return True
            if value not in options:
                return False
            report(value)
            notify(
                room, actor, timing.FOLLOWUP[kind] + s.script.tables["clues"][value[4:]]
            )
            return True
        ctx = context(s, actor, "qbox", 0)
        entry = next(
            (
                (i, x)
                for i, x in enumerate(ctx["examples"])
                if x["qa"] and x["intent"] == value
            ),
            None,
        )
        if not entry:
            return False
        i, x = entry
        if x["qa"] not in s.state.qa:
            notify(room, actor, timing.FOLLOWUP[kind])
            display(s, ctx, x["text"], i, x["facts"])
            at = room.early_questions[value]
            question = next(
                row["line"]["text"] for row in s.dialogue if row["at"] == at
            )
            room.followups.append(
                dict(
                    speaker=actor,
                    channel="qbox",
                    question=question,
                    text=x["text"],
                    at=len(s.records),
                )
            )
        room.answered[value] = x["qa"]
        return True
    if kind in ("honest", "report_shadow"):
        state = timing.observation(s, kind)
        if not state:
            return True
        if kind in stage["choices"]:
            s.apply(dict(op="choice", name=kind))
        elif state in options:
            report(state)
        else:
            return False
    elif kind == "pact":
        if actor in s.state.bound:
            return True
        if "bind_" + actor not in stage["choices"] or not timing.private_open(s, actor):
            return False
        s.apply(dict(op="choice", name="bind_" + actor))
        room.signals[actor] = value
    elif kind == "appeal":
        if s.state.counts.get(value):
            return True
        if value not in options or not timing.private_open(s, actor):
            return False
        report(value)
    else:
        if kind == "forward":
            if value not in room.answered:
                return False
            value = room.answered[value]
            table = "qa"
            content = s.state.qa[value]
        else:
            table = "vod"
            content = s.script.tables["vod"][value]
        event = timing.verified(s, actor, table, value)
        if not event:
            return False
        if not timing.private_open(s, actor) and event not in (
            "wake_clip",
            "wake_reply",
        ):
            return False
        report(event, key=value, content=content)
    notify(room, actor, timing.FOLLOWUP[kind])
    return True


def forwarded_question(room, pair):
    """Match the actual wait reply in this branch, never a client-supplied answer."""
    lines = {r["at"]: r["line"] for r in room.session.dialogue}
    for name, at in room.early_questions.items():
        if name not in timing.QUESTIONS:
            continue
        q, a = lines.get(at, {}), lines.get(at + 1, {})
        if (
            q.get("channel") == "qbox"
            and not q.get("actor")
            and q.get("text") == pair.get("q")
            and a.get("actor") == "提问箱"
            and a.get("text") == pair.get("a") == timing.RECEIVED["question"]
        ):
            return name
    return ""
