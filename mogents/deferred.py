"""Retain typed observations, not executable commands or a second copy of the chat."""

from . import dialogue
from .monet_contract import context, timing


def keep(room, actor, kind, value, message_id):
    # One current proposal per recipient. Clips are distinct facts.
    key = (
        actor,
        kind,
        value if kind in ("vod", "question", "forward", "appeal") else "",
    )
    room.pending[key] = dict(actor=actor, kind=kind, value=value, message_id=message_id)


def notify(room, actor, kind, point, *, intent="", evidence=None):
    room.pending_speech.append(
        dict(actor=actor, kind=kind, task=point, intent=intent, evidence=evidence)
    )


async def flush(room):
    s = room.session
    while room.pending_speech:
        item = room.pending_speech.pop(0)
        actor = item["actor"]
        kind = item.pop("kind")
        channel = "qbox" if actor == "提问箱" else "dm:" + actor
        question = None
        if kind == "question":
            at = room.early_questions[item["intent"]]
            question = next(
                row["line"]["text"] for row in s.dialogue if row["at"] == at
            )
        out = await dialogue.speak(
            room, channel=channel, decision=kind, message=question, **item
        )
        if not out["line"]:
            continue
        line = dict(speaker=actor, channel=channel, text=out["line"], at=len(s.records))
        if question:
            line["question"] = question
            if item["intent"] in timing.QUESTIONS:
                qa = next(
                    x.qa
                    for x in s.script.beats[s.state.node].examples
                    if x.intent == item["intent"] and x.qa in s.state.qa
                )
                room.answered[item["intent"]] = qa
                resolve(room)
        room.followups.append(line)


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
                room,
                actor,
                kind,
                timing.FOLLOWUP[kind] + s.script.tables["clues"][value[4:]],
                intent=value,
            )
            return True
        ctx = context(s, actor, "qbox", 0)
        example = next(
            (x for x in ctx["examples"] if x["qa"] and x["intent"] == value), None
        )
        if not example:
            return False
        if example["qa"] in s.state.qa:
            room.answered[value] = example["qa"]
        else:
            notify(room, actor, kind, timing.FOLLOWUP[kind], intent=value)
        return True
    evidence = None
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
        evidence = dict(key=value, content=content)
    notify(room, actor, kind, timing.FOLLOWUP[kind], evidence=evidence)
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
            and a.get("channel") == "qbox"
            and a.get("text") == pair.get("a")
        ):
            return name
    return ""
