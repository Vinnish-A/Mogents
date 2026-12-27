"""Validate references against this session, independently of the classifier."""

import re
import unicodedata

from .grounding import DAY, NUMBERS, PRIVATE, asks_access, reference
from .monet_contract import knowledge, rules, timing


def asks(line):
    return line["channel"] == "qbox" and not line.get("actor")


PEN = re.compile("笔(?!仙|记|试)|旧东西|旧物|那件东西|原主")
DOOR = re.compile("(?<![敲开])门(?!铃|外)|进去|进得|送进|送过去|送到|怎么送|怎么还|走到")


ABOUT = {
    "小满": re.compile("小满|考研|考试|备考|上岸|落榜"),
    "27": re.compile("27|二十七|室友|句号|潜水"),
    "芝士焗饭": re.compile("芝士|焗饭|外卖|敲.{0,2}门"),
    "夜航": re.compile("夜航|三年|老观众|最早"),
}


def on_the_box(session, actor, text, events):
    """提问箱人人看得见。玩家问到了、又跟他说起这件事，他自己就翻得到，不用玩家把原话再递一遍。"""
    def open_for(key):
        return key in session.state.qa and key + "_" + actor in events

    pen, door = PEN.search(text), DOOR.search(text)
    if pen and open_for("old_pen"):
        return "qa:old_pen"
    if door and open_for("inside") and (
        pen or session.state.counts.get("old_pen_" + actor)
        or re.search("那扇门|她.{0,8}有门|门是有的|那边.{0,4}门|找不到.{0,4}门", text)
    ):
        return "qa:inside"
    return ""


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


OWNERS = {"小林": "868", "阿柚": "655", "汽水": "412"}
TRIAL_EVENTS = ("ask_hidden", "ask_hidden_late")
NUMBERED_ZERO = re.compile(r"第\s*[0零〇]\s*天")
# 问的是不是还漏了一场。只追问某场里的笔、人物或时长，仍按原来的问题处理。
MORE_RECORDINGS = re.compile(
    r"(?:还有|有没有|有无|别的|其他|其它|另外|哪一?场).{0,7}"
    r"(?:藏|没(?:有)?(?:公开|放出|挂出)|没[在上]列表).{0,6}(?:回放|录像|视频|直播|录播|vod|场)"
    r"|(?:还有|有没有)(?:没有)?(?:别的|其他|其它|另外的|更早的|一场)(?:回放|录像|录播)"
    r"|(?:列表|清单)(?:外|之外|以外).{0,8}(?:录像|回放|录播)"
    r"|(?:还|又|偷偷)藏了?(?:哪|几|一|别的|其他).{0,3}(?:场|回放|录像)"
    r"|(?:就|只有|只剩)这(?:三|3)场(?:了|吗|而已)|不止这(?:三|3)场吧"
    r"|这(?:三|3)场(?:就|是)?全(?:了|部)"
    r"|除了这(?:三|3)(?:场|天).{0,4}还(?:有|藏).{0,4}(?:场|回放|录像)",
    re.I,
)
FIND_TRIAL = re.compile(
    r"(?:有过?|有没有|看|找|翻|放|藏)(?:一场|过|那场)?试播(?:吗|没|呢|过|呀|啊|[?？。]|$)"
    r"|试播(?:那场|的)?(?:回放|录像)?(?:还有|有没|能看|在哪|呢|还在|找不到|被藏|还能看)"
    r"|(?:第[一1]天|正式开播|首播)(?:开播)?(?:之|以)?前.{0,8}(?:播过|开过播|直播过|试播过|录过)"
)


def trial_request(text, selected, events):
    event = next((key for key in TRIAL_EVENTS if key in events), None)
    if not event:
        return ""
    q = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    if re.search(r"不想看|不用找|别放出来|不要公开", q):
        return ""
    more = MORE_RECORDINGS.search(q)
    if NUMBERED_ZERO.search(q) and not (more and re.search("除了|别的|另外|其他", q)):
        return ""
    # 档案号可能是问题的出处（“412 里说的试播还能看吗”），也可能就是他要找的那场。
    day, _ = reference(q)
    if (day in OWNERS.values() or any(name in q for name in OWNERS)) and not re.search(
        r"除了|之外|试播|更早|以外|除去", q
    ):
        return ""
    if not more and re.search(r"试播.{0,12}(?:笔|椅子|谁坐|时长|几分钟)", q):
        return ""
    if more or FIND_TRIAL.search(q) or selected in TRIAL_EVENTS:
        return event
    return ""


def resolve_replay(text, selected, events=()):
    """Asking after one person by name means that person's day."""
    if hidden := trial_request(text, selected, events):
        return hidden
    if selected in TRIAL_EVENTS:
        selected = "zero" if NUMBERED_ZERO.search(text) else ""
    day, _ = reference(text)
    if day == "0":
        return selected
    # 在提问箱里只打场次也是在找那一场。日期、榜单等另有所问的句子不算。
    if day and re.fullmatch(
        r"(?:请问|想看|我想看|能看看|看看|找一下|想找|我想找)?第?"
        r"(?:412|655|868|四百一十二|六百五十五|八百六十八)(?:天|那天|那场)?"
        r"(?:的?(?:回放|录像))?(?:呢|吗|去哪了|怎么了|发生了什么|发生了啥|在哪|在哪儿|还有吗)?",
        re.sub(r"[\s，,。！？!?~～…]", "", unicodedata.normalize("NFKC", text)),
    ):
        return "ask_" + day
    if day and asks_access(text):
        return "ask_" + day
    days = [day for name, day in OWNERS.items() if name in text]
    if len(days) == 1 and re.search("回放|录像|那场", text) and asks_access(text):
        return "ask_" + days[0]
    return "ask_" + days[0] if selected in timing.REPLAYS and len(days) == 1 else selected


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
        mentioned, at = reference(req.text)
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
