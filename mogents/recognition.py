"""Validate references against this session, independently of the classifier."""

import re

from .grounding import PRIVATE, reference
from .monet_contract import knowledge, rules


def forwarded_key(session, req):
    """None means absent, an empty key means genuine but not registered evidence."""
    rows = session.dialogue
    if req.forwarded_qbox:
        q, a = (req.forwarded_qbox.get(k) for k in ("q", "a"))
        for i in range(len(rows) - 1, 0, -1):
            prev, line = rows[i - 1]["line"], rows[i]["line"]
            if (
                prev.get("actor")
                or prev["channel"] != "qbox"
                or prev["text"] != q
                or line.get("actor") != "提问箱"
                or line["text"] != a
            ):
                continue
            record = session.records[rows[i]["at"] - 1]
            cmd = record["command"]
            if cmd["op"] != "display":
                return ""
            node = next(
                c["node"]
                for c in reversed(session.checkpoints)
                if c["at"] <= rows[i]["at"]
            )
            key = session.script.beats[node].examples[cmd["index"]].qa
            if key not in session.state.qa:
                return ""
            return key
    return None


def resolve_clip(session, actor, text, selected):
    # The resident's own line identifies the scene, not Xiaolin's speech habit.
    day, at = reference(text)
    if (
        day == "868"
        and at is not None
        and selected in ("", "quote", "868:chat", "868:end")
        and day in rules.replay_catalog(session)
        and knowledge.clip_matches("868:end", at)
        and knowledge.own_line(actor, knowledge.excerpt(day, at), text, "")
    ):
        return "868:end"
    return selected


def evidence(session, req, events, ref=""):
    """A quoted question and its displayed answer must be adjacent in this run."""
    if not req.channel.startswith("dm:"):
        return "", {}
    if req.forwarded_qbox is not None:
        key = forwarded_key(session, req)
        if key:
            return verified_event(session, events, "qa", key, session.state.qa[key])
        return "", {}
    if ref.startswith("qa:"):
        key = ref[3:]
        if key in session.state.qa:
            return verified_event(session, events, "qa", key, session.state.qa[key])
        return "", {}
    table = session.script.tables.get("vod", {})
    if ref in table:
        day = ref.split(":")[0]
        mentioned, at = reference(req.text)
        if PRIVATE.search(req.text) and not re.search(
            "回放|片尾|弹幕|评论|告别|别关页面|敲门|口头禅|椅背|暂停", req.text
        ):
            return "", {}
        if mentioned == day and not knowledge.clip_matches(ref, at):
            return "", {}
        if (
            day == "0"
            or {"868": "八百六十八", "412": "四百一十二", "655": "六百五十五"}[day]
            in req.text
            or day in re.findall(r"(?<![0-9])[0-9]+(?![0-9])", req.text)
        ):
            return verified_event(session, events, "vod", ref, table[ref])
    return "", {}


def verified_event(session, events, table, key, value):
    candidates = []
    for event in events:
        e = session.script.events[event]
        if e.verify == table and (e.record is None or e.record == key):
            candidates.append(event)
    if not candidates:
        return "", {}
    # An independent record takes precedence over a second confirmation.
    event = min(candidates, key=lambda x: ("confirm" in x, "rest" in x))
    return event, dict(key=key, content=value)
