"""Validate references against this session, independently of the classifier."""

import re

from .grounding import DAY, NUMBERS, PRIVATE, asks_access, reference
from .monet_contract import knowledge, rules


def asks(line):
    return line["channel"] == "qbox" and not line.get("actor")


def forwarded_key(session, req):
    """None means absent, an empty key means genuine but not registered evidence."""
    rows = session.dialogue
    if req.forwarded_qbox:
        q, a = (req.forwarded_qbox.get(k) for k in ("q", "a"))
        for i in range(len(rows) - 1, 0, -1):
            line = rows[i]["line"]
            if line.get("actor") != "提问箱" or line["text"] != a:
                continue
            # A late answer comes after other talk. Otherwise the question is the line before.
            asked = [r["line"] for r in rows[:i]]
            asked = asked[-1:] if asks(asked[-1]) else asked
            if not any(asks(x) and x["text"] == q for x in asked):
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
    # Word for word from the recording: it counts whatever the classifier thought.
    if day == "868" and session.script.tables["vod"]["868:chat"].split("（")[0] in text:
        return "868:chat"
    if not selected and re.search("(?:小林|他).{0,4}口头禅", text) and re.search("什么|哪句|啥|？|\\?", text):
        return "quote"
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
        if day not in rules.replay_catalog(session):
            return "", {}
        if asks_access(req.text) and not re.search(
            r"片尾|最后|结尾|弹幕|评论|口头禅|椅|影子|人影|暂停|小声|告别|考研|考试|旧笔|笔筒|请笔仙|\d[:：]\d", req.text
        ):
            return "", {}
        # 玩家说“小林那段”也能指向 868。没写天数时，仍须核对他给出的时间。
        mentioned, at = reference(req.text, default_day=day)
        # 「小林私聊我说314亮着」只是他的一面之词；说得出画面的才是回放里的事。
        if PRIVATE.search(req.text) and not re.search(
            "回放|录像|片尾|最后|结尾|弹幕|评论|告别|别关页面|敲门|口头禅|椅|影子|人影|背后|身后|画面|暂停", req.text
        ):
            return "", {}
        if mentioned == day and not knowledge.clip_matches(ref, at):
            return "", {}
        # The classifier chose the scene. Only a different day overrules it.
        days = {NUMBERS.get(x := m[1] or m[2] or "0", x) for m in DAY.finditer(req.text)}
        days |= set(re.findall(r"(?<!\d)(\d{1,4})\s*天", req.text))
        if not days or day in days:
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
