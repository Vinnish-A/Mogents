"""Plan one action from a single actor's Monet view. Never apply story effects here."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
from pathlib import Path

from . import dialogue, glory_clues, glory_notes, usage
from .monet_contract import GLORY_NAMES, glory_admissions

log = logging.getLogger("mogents")
_DATA = Path(__file__).with_name("data")
_DM = (_DATA / "glory_dm.md").read_text(encoding="utf-8")
_NOTES = (_DATA / "glory_notes.md").read_text(encoding="utf-8")
_TURN = (_DATA / "glory_turn.md").read_text(encoding="utf-8")
_ROUTE = (_DATA / "glory_route.md").read_text(encoding="utf-8")
_NEWCOMER = (_DATA / "glory_newcomer.md").read_text(encoding="utf-8")
_INTENT = (_DATA / "glory_intent.md").read_text(encoding="utf-8")

# Only these channels allow wording changes. An accepted Tab keeps its exact spelling.
_SPEECH = {"public", "dm", "question", "reply", "draft", "edit"}
_PERSONAL = {
    "draft",
    "accept",
    "reject",
    "edit",
    "inspect",
    "wait",
    "interrupted",
    "enter",
}
_VISIBLE = _PERSONAL | {
    "public",
    "reply",
    "order",
    "question",
    "gray",
    "dm",
    "promise",
    "exit",
    "relogin",
    "kick",
    "reconnect",
}
_WINDOW = re.compile("翻看公屏|翻看提问箱|打开和.+的私聊")
_GRAY_CHOICES = {"accept", "reject", "edit"}


def _perceptions(actor, events):
    """Drop bookkeeping fields, actual authors of suggestions, and global sequence IDs."""
    for e in events:
        if e["kind"] not in _VISIBLE:
            continue
        who, kind, to = e["actor"], e["kind"], e["target"]
        if kind == "gray":
            if to != actor:
                continue
            who = ""
        elif kind == "question":
            if who != actor:
                who = ""
            to = ""
        elif kind in ("dm", "promise") and actor not in (who, to):
            continue
        elif kind in _PERSONAL and actor != who:
            continue
        row = dict(kind=kind, actor=who, target=to, text=e["text"])
        if kind == "dm" and e.get("quotes"):
            row["quotes"] = list(e["quotes"])
        yield row


def _agenda(view):
    """Only a live personal plan can nominate the next action."""
    if view["actor"] == "newcomer" or not view.get("plan"):
        return []
    return [i for i, action in enumerate(view["actions"]) if action.get("advance")]


def _notebook(events):
    """Retain actual screen observations, including both sides of a revoked promise."""
    notes = []
    agreements = set()
    for e in events:
        if e["kind"] == "promise":
            agreements.add(e["actor"])
        if e["kind"] == "promise" or (
            e["kind"] == "dm"
            and e["actor"] in agreements
            and e["text"] == "刚才说的不算了"
        ):
            notes.append(e)
        elif (
            e["kind"] == "inspect"
            and not _WINDOW.fullmatch(e["text"])
            and e not in notes
        ):
            notes.append(e)
    return notes


def _record_index(view):
    """Index this actor's chronological input. Never copy a global event ID or draft."""
    records = view["records"]
    windows = {**GLORY_NAMES, "public": "公屏", "box": "提问箱", "archive": "回放"}
    return {
        "当前窗口": windows[view["focus"]],
        "提问箱": [
            {"编号": pair["id"], "问题": pair["question"], "回答": pair["answer"]}
            for pair in records["box"]
        ],
        "私聊": {
            GLORY_NAMES[actor]: [e["id"] for e in thread]
            for actor, thread in records["conversations"].items()
        },
        "公屏": [e["id"] for e in records["public"]],
        "本人操作": [e["id"] for e in records["notebook"]],
        "未读条数": {windows[name]: count for name, count in records["unread"].items()},
    }


def turn_input(view):
    """Serialize an allowlist, not a raw view. No scenario labels, hidden intents or weights."""
    events = list(_perceptions(view["actor"], view["events"]))
    for i, e in enumerate(events, 1):
        e["id"] = i
        e["actor"] = GLORY_NAMES.get(e["actor"], "")
        e["target"] = GLORY_NAMES.get(e["target"], "")
    newcomer = view["actor"] == "newcomer"
    plan = {} if newcomer else view.get("plan", {})
    private = (
        {"先前的经历": _notebook(events)}
        if newcomer
        else {
            "你记得": view["profile"],
            "眼下想办的事": view["goal"],
            "先前的经历": view["memory"],
            "手上挂着的事": view.get("pending", []),
            "已经等了多久": view.get("waiting_ticks", 0),
        }
    )
    return {
        "你": GLORY_NAMES[view["actor"]],
        "私人草稿": view.get("notes", {}),
        **private,
        **(
            {
                "正在追查": {
                    "事情": plan["topic"],
                    "已经做过": plan["progress"],
                    "下一步": plan["next"],
                }
            }
            if plan
            else {}
        ),
        "你看见的事": events,
        **({"核对记录": _record_index(view)} if "records" in view else {}),
        "核实过的原话": view.get("evidence", []),
        "双方的约定": view.get("agreements", []),
        "还没做完": _agenda(view),
        "这次能做的事": [
            {
                "index": i,
                **({"用意": a["aim"]} if not newcomer and a.get("aim") else {}),
                "kind": a["kind"],
                "target": GLORY_NAMES.get(a["target"], ""),
                # Free wording is composed from what this person knows. Local rehearsal
                # lines should never seed the model with something it has not discovered.
                "text": ""
                if a["kind"] in _SPEECH and not a.get("fixed")
                else a["text"],
            }
            for i, a in enumerate(view["actions"])
        ],
    }


def choose_actor(views, last):
    """Choose among active views. Delay eventually outweighs repeated interruptions."""

    def score(view):
        actor, tick = view["actor"], view["tick"]
        age = tick - last.get(actor, -1)
        kinds = {a["kind"] for a in view["actions"]}
        if "reconnect" in kinds:
            urgency = 9
        elif kinds & _GRAY_CHOICES:
            urgency = 8
        elif "reply" in kinds:
            urgency = 3
        elif any(a.get("window") for a in view["actions"]):
            urgency = 1
        else:
            urgency = 0
        return age + urgency, age, view.get("initiative", 0)

    active = [
        v
        for v in views
        if not v.get("writing") and any(a["kind"] != "wait" for a in v["actions"])
    ]
    return max(active, key=score)["actor"] if active else None


# Soft matching between the last visible utterance and text Monet has already
# authorized for this speaker/channel. These scores cannot award a plot fact.
_TOPICS = [
    re.compile(pattern)
    for pattern in (
        "饿|外卖|吃|饭|凉了|趁热",
        "题|极限|卷子|这页|一页|进度|写完|写到",
        "听到|听见|听清|注意听|敲|声音|几下|雨声",
        "小林|账号|的号|名字|亮着",
        "输入|灰字|删除|删掉|打的|打字|那句|再打|念出来|行字",
        "在吗|刚进|刚来|直播|新同学",
        "班|多久|第.{1,4}天就|待了",
        "动作|点播|点个|积分|比心|站起来|点什么",
        "笔|桌沿",
        "休息|歇|累",
        "盯|看我|看谁",
        "关页|断网|退出|离开|敢关|不关|别关|真关",
        "画面|屏幕|卡了|卡住",
    )
]


def _topics(text):
    return {i for i, pattern in enumerate(_TOPICS) if pattern.search(text)}


def _rehearsal_choices(actions):
    # Only the model can compose an unscripted anonymous question.
    return [i for i, a in enumerate(actions) if a["kind"] != "question" or a["text"]]


def _explore(events, actions):
    """Offline newcomer. Rank visible controls and read messages, never scenario weights."""
    own = [e for e in events if e["actor"] == "newcomer"]
    asked = set()
    has_followed_up = False
    for e in own:
        if e["kind"] == "dm" and "笔" in e["text"]:
            asked.add(e["target"])
        elif asked and e["kind"] == "inspect" and not _WINDOW.fullmatch(e["text"]):
            has_followed_up = True
    invited = {e["target"] for e in own if e["kind"] == "dm" and "救我" in e["text"]}
    last_switch = (
        own and own[-1]["kind"] == "inspect" and _WINDOW.fullmatch(own[-1]["text"])
    )

    replies = {
        e["actor"] for e in events if e["kind"] == "dm" and e["target"] == "newcomer"
    }
    # Someone currently participating is easier to approach than a silent name.
    active = {e["actor"] for e in events[-12:] if e["kind"] in {"public", "dm"}}
    pen_witnesses = {
        e["actor"]
        for e in events
        if e["kind"] in {"public", "dm"}
        and e["actor"] != "newcomer"
        and re.search("笔|桌沿|掉.+来", e["text"])
    }
    mentioned_days = {
        day
        for e in events
        if e["kind"] in {"reply", "dm", "public"} and e["actor"] != "newcomer"
        for day in re.findall(r"第\s*(\d+)\s*天", e["text"])
    }
    shared = {
        e["target"] for e in own if e["kind"] == "dm" and "最后那一段" in e["text"]
    }
    # A clip is for the person comparing notes with me. Their private concerns
    # never enter this decision. Finish reading and sharing before asking for help.
    reading = any(
        re.search(r"第\s*\d+\s*天的回放|打开了第\s*\d+\s*天", a["text"])
        for a in actions
    )
    pressure = any(
        e["kind"] in {"gray", "dm", "public"}
        and e["actor"] != "newcomer"
        and re.search("再试一次|敢不敢|再惹她", e["text"])
        for e in events[-8:]
    )

    def score(action, line):
        kind = action["kind"]
        target = action["target"]
        if kind in {"edit", "accept"}:
            # Prefer a private correction over publishing another person's words.
            return 9 if "输入框" not in line else 8
        if kind == "public" and line:
            if re.search("偏要|把我怎么样", line):
                return 9 if pressure else 0
            return 8
        if kind == "dm" and line:
            if "最后那一段" in line:
                return 7 if target in asked else 3
            if "救我" in line:
                if invited or reading:
                    return 3
                if target in shared and target in replies:
                    return 6.75
                return 6.25 if target in shared else 4
            if not asked or (
                len(asked) == 1 and has_followed_up and not asked & pen_witnesses
            ):
                if target in pen_witnesses:
                    return 7.5
                return 7.25 if target in active else 7
            return 3
        if kind == "question" and mentioned_days.intersection(
            re.findall(r"第\s*(\d+)\s*天", line)
        ):
            return 7
        if kind == "inspect" and _WINDOW.fullmatch(line):
            if last_switch:
                return 3
            return 6.5 if line != "翻看公屏" else 4
        if kind == "draft" and not any(e["kind"] == "draft" for e in own):
            return 4
        return {
            "order": 8,
            "inspect": 6,
            "question": 6,
            "enter": 5,
            "reconnect": 9,
            "exit": 8,
            "reject": 7,
            "wait": 1,
        }.get(kind, 2)

    # The contract's list order is not advice. Resolve ties on the visible label.
    def order(i):
        action = actions[i]
        label = (
            action["text"]
            if action.get("fixed") or action["kind"] not in _SPEECH
            else ""
        )
        return -score(action, label), action["target"], action["kind"], label

    index = min(_rehearsal_choices(actions), key=order)
    action = actions[index]
    return {"index": index, "text": action["text"]}


def _local(view):
    """Rank permitted actions and use only this channel's authored lines."""
    actor = view["actor"]
    events = list(_perceptions(actor, view["events"]))
    if actor == "newcomer":
        return _explore(events, view["actions"])
    agenda = _agenda(view)
    own = [e for e in events if e["actor"] == actor]
    mine = [e["text"] for e in own]
    recent_dms = [e["target"] for e in own[-4:] if e["kind"] == "dm"]
    # Do not answer a DM in public. A recipient may decline, or first compare notes.
    incoming = {}
    public = ""
    for e in events:
        if e["kind"] == "dm":
            if e["target"] == actor:
                incoming[e["actor"]] = e["text"]
            else:
                incoming.pop(e["target"], None)
        elif e["kind"] == "public" and e["actor"] != actor:
            public = e["text"]
    quiet = not any(e["kind"] == "public" for e in events[-4:])
    initiative = view.get("initiative", 0)
    phase = (initiative + view["tick"] + len(mine)) % 4
    waiting = view.get("waiting_ticks", 0)

    def score(i):
        a = view["actions"][i]
        kind, text = a["kind"], a["text"]
        weight = a.get("priority", 0)
        if kind in _GRAY_CHOICES or kind == "reconnect":
            return weight + 16, text
        if a.get("fixed"):
            if kind == "reply":
                weight += 2
            elif kind == "inspect" and a.get("window") and weight >= 4:
                weight += 1
            return weight, text
        if kind == "wait":
            return weight + (
                1.5 if phase == 0 and not incoming and waiting < 8 else 0
            ), text
        if kind not in _SPEECH:
            return weight, text
        if kind == "dm":
            # A personal verification or report already handles this question.
            # Do not race it with a generic response just because a DM arrived.
            if (
                any(
                    view["actions"][j].get("compare")
                    or view["actions"][j].get("report")
                    for j in agenda
                )
                and a["target"] == "newcomer"
            ):
                return weight, text
            topic = incoming.get(a["target"], "")
            weight += 3 if topic else -0.5
            if recent_dms.count(a["target"]) >= 2:
                weight -= 3
            if not topic and recent_dms:
                weight -= len(recent_dms) / 2
        else:
            topic = public
            if kind == "public":
                weight += 1.5 if quiet else -0.5
            if kind == "draft":
                if weight == 5:
                    weight -= 3 if phase in (0, 1) else 0
                elif phase == 0:
                    weight -= 1.5
        reference = _topics(topic)

        def wording(line):
            links = _topics(line)
            relevance = 2 if reference & links else 0
            if reference and "小林" in topic and "小林" in line:
                relevance += 0.5
            if kind == "reply":
                if not relevance:
                    relevance -= 1.5
                if re.search(r"第\d+题", line) and not re.search(
                    "第几|哪[题道]|写到", topic
                ):
                    relevance -= 2
            if kind == "dm" and topic:
                # After a direct question prefer a statement over echoing the question.
                question = re.search(r"[？?]|几下|谁|哪儿|多少|吗$|没$", line)
                if question and reference & links:
                    relevance -= 0.75
                if not relevance and links:
                    relevance -= 1
            recency = 5 if line in mine[-6:] else 2 if line in mine else 0
            return relevance - recency

        candidates = a.get("variants", ())
        if candidates:
            text = max(dict.fromkeys([text, *candidates]), key=wording)
        return weight + wording(text), text

    options = [score(i) for i in range(len(view["actions"]))]
    for i in agenda:
        # Only count personal choices where a continuation was actually possible.
        # A newly visible contradiction (priority 8) must still break through.
        weight, line = options[i]
        bonus = min(5, 2 + view["plan"]["missed"])
        options[i] = max(weight, min(7.5, weight + bonus)), line
    index = max(_rehearsal_choices(view["actions"]), key=lambda i: options[i][0])
    return {"index": index, "text": options[index][1]}


async def _generate(task, system, data):
    try:
        async with usage.track("glory:" + task), dialogue.SEM:
            result = await asyncio.to_thread(
                dialogue.client().chat,
                system_prompt=system,
                user_prompt=json.dumps(data, ensure_ascii=False),
                temperature=0.45 if task == "turn" else 0.05,
                max_tokens=480 if task == "turn" else 150,
            )
            if result.filtered:
                raise ValueError("filtered")
            output = json.loads(result.content)
            if not isinstance(output, dict):
                raise ValueError("expected object")
            return output
    except Exception as exc:
        # Provider error bodies and parse exceptions can contain the prompt or nickname.
        log.warning("glory %s failure: %s", task, type(exc).__name__)
        raise RuntimeError("glory generation failed") from None


def _discloses(line, forbidden):
    compact = re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", line))
    return any(word in compact for word in forbidden)


async def propose(view, *, mode="model"):
    """Only return a suggestion. Commit against this same view, never a later turn."""
    actions = view["actions"]
    if len(actions) == 1 and actions[0].get("settlement") and actions[0].get("fixed"):
        return {"index": 0, "text": actions[0]["text"]}
    if mode == "local":
        return _local(view)
    if mode == "model":
        return await _model(view)
    raise ValueError("unknown glory mode")


async def classify_question(line):
    """Classify anonymous free text with the original room's question categories."""
    from .critical import OPTIONS, PROMPTS
    from .monet_contract import timing

    options = {k: OPTIONS["box"][k] for k in timing.QUESTIONS}
    result = await _generate(
        "community_question",
        PROMPTS["system"] + PROMPTS["附加字段"],
        {"频道": "qbox", "选项": options, "玩家的话": line},
    )
    if result.get("seen") is True:
        return "found_out"
    choice = result.get("choice")
    if not isinstance(choice, str) or choice not in {*options, "none"}:
        log.warning("glory invalid question classification")
        raise RuntimeError("invalid question classification")
    return choice


async def classify_dm(view, line):
    """Independent recognition. The sender's model cannot label its own claims."""
    from .critical import OPTIONS

    name = GLORY_NAMES[view["actor"]]
    labels = {
        k: description
        for k, description in OPTIONS["private"].items()
        if k.endswith("_" + name)
        and k.split("_", 1)[0]
        in {"reason", "appeal", "together", "next", "callout", "thousand"}
    }
    proofs = view["evidence"]
    if proofs:
        labels["false_" + name] = "冒称原件里有某句话，和实际记录相矛盾。"
    packet = turn_input(view)
    data = {
        "收信人": name,
        "私聊原文": line,
        "话术": labels,
        "原件": proofs,
        "本人读到的记录": packet["你看见的事"],
    }
    result = await _generate("cooperation", _DM, data)
    event = result.get("event")
    if (
        not isinstance(event, str)
        or event not in {*labels, "none"}
        or type(result.get("invitation")) is not bool
    ):
        log.warning("glory invalid DM classification")
        raise RuntimeError("invalid DM classification")
    return result["invitation"] and "救我" in line, event


async def plan_route(observation, *, mode):
    """The keypad first becomes visible after entering. No session or answers here."""
    events = list(_perceptions("newcomer", observation["events"]))
    worn = observation["worn"]
    if mode == "local":
        return glory_clues.infer(events, worn)
    if mode != "model":
        raise ValueError("unknown glory mode")
    for event in events:
        event["actor"] = GLORY_NAMES.get(event["actor"], "")
        event["target"] = GLORY_NAMES.get(event["target"], "")
    return await _generate(
        "route",
        _ROUTE,
        {
            "掉漆的按键": worn,
            "亲眼见过的记录": _notebook(events),
            "进楼前的消息": events,
        },
    )


def _resident_conflict(view, action, line):
    """Guard assertions about actions. A question, denial or invitation isn't an oath."""
    if view["actor"] in {"momo", "newcomer"} or action["kind"] not in {"dm", "public"}:
        return ""
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", line))
    # Keep genuine questions and reported speech distinct from affirmations.
    compact = re.sub(r"(?:^|(?<=[。!?]))[^。!?]*[?]", "", compact)
    if (
        re.search(
            r"(?:我信(?:了|你)|我相信|我确定|我确认).{0,12}(?:笔在你|你.{0,6}(?:拿到|捡到|接住|拿着).{0,4}笔)"
            r"|(?:那支|这支|旧)笔(?:的确|确实|真的|肯定)在你(?:手|那)",
            compact,
        )
        and not {"old_pen", "inside"} <= glory_admissions(view["events"]).keys()
    ):
        return "他说自己拿到了笔，这还是他的一面之词。说清你自己能核对到哪一步。"
    asking = any(
        a.get("decline") and action["target"] == a["target"] for a in view["actions"]
    )
    if asking and (dialogue.promises(compact) or re.fullmatch("嗯+[。!]*", compact)):
        return "对方在求你立约。普通回话不能替你答应，明确说出顾虑或拒绝。"
    if re.search(
        r"(?<!你说)(?<!听说)(?:27|夜航|小满|芝士(?:焗饭)?)(?:也|已经|都|早就){0,2}答应(?:了|你|过)",
        compact,
    ):
        return "别替别人说他已经答应了。"
    if re.search(
        r"我(?:就|会|马上|立刻|一定|肯定|保证|到时|负责|帮你){1,3}"
        r"(?:断网|退网|拔网线|关掉?(?:网?页|窗口)|下线)"
        r"|(?:你发|你喊|暗号|救我).{0,12}我(?:就|会|马上|立刻)?(?:退|断|关|拔)"
        r"|我(?:已经|早就|都)?答应(?:你|过你|了).{0,8}(?:断网|退网|关|拔)",
        compact,
    ) and not (
        action["target"] == "newcomer"
        and any(
            e["kind"] == "promise" and e["actor"] == view["actor"]
            for e in view["events"]
        )
        and not any("后来撤回" in text for text in view.get("agreements", []))
    ):
        return "普通回话不能捏造退网约定，也不能替别人答应。"
    if re.search(
        r"(?:我|我们)(?:也|都|刚刚?|亲眼|确实){0,3}(?:看见|看到|瞧见).{0,12}"
        r"(?:笔.{0,10}(?:你那|你手|你屏幕|新人那|我这|我屏幕)|(?:你那|你手|你屏幕|新人那).{0,10}笔)"
        r"|(?:那支|这支|旧)笔(?:也|就)?(?:掉|落|滚)(?:到|在)了?我(?:这|屏幕|手)",
        compact,
    ):
        return "你只能看到自己的屏幕。别把别人说的事当成亲眼看见的。"
    return ""


async def _model(view):
    data = turn_input(view)
    system = _NEWCOMER if view["actor"] == "newcomer" else _TURN
    system += "\n" + _NOTES
    output = await _generate("turn", system, data)
    notes = glory_notes.edits(
        output.get("notes"), view["actor"], len(data["你看见的事"])
    )
    index = output.get("index")
    retry = type(index) is not int or not 0 <= index < len(view["actions"])
    if retry:
        log.warning("glory invalid action index, requesting correction")
        data["这次重写"] = (
            "只从这次能做的事中选一个整数 index。不要用记录编号。保留草稿，只返回 index 和 text。"
        )
        output = await _generate("turn", system, data)
    pick = await _resolve(view, data, system, output, retry)
    if notes:
        pick["notes"] = notes
    return pick


async def _resolve(view, data, system, output, retried):
    index = output.get("index")
    if type(index) is not int or not 0 <= index < len(data["这次能做的事"]):
        log.warning("glory invalid action index")
        raise RuntimeError("invalid glory action index")
    action = view["actions"][index]
    original = action["text"]
    if action["kind"] not in _SPEECH or action.get("fixed"):
        return {"index": index, "text": original}

    forbidden = [] if view["actor"] == "newcomer" else view.get("forbidden", [])
    for attempt in range(int(retried), 2):
        line = output.get("text")
        issue = ""
        if isinstance(line, str) and line.strip() and not _discloses(line, forbidden):
            issue = _resident_conflict(view, action, line)
            if not issue:
                pick = {"index": index, "text": line.strip()}
                quotes = output.get("quotes")
                if action["kind"] == "dm" and isinstance(quotes, list):
                    available = {
                        row["编号"]
                        for row in data.get("核对记录", {}).get("提问箱", [])
                        if row["回答"]
                    }
                    selected = list(
                        dict.fromkeys(
                            i for i in quotes if type(i) is int and i in available
                        )
                    )
                    if selected:
                        pick["quotes"] = selected
                return pick
        if not attempt:
            # Preserve the chosen action. Do not echo rejected text, author-only labels
            # or forbidden tokens to the next prompt.
            log.warning("glory speech needs rewrite")
            data["这次能做的事"] = [data["这次能做的事"][index]]
            data["还没做完"] = [i for i in data["还没做完"] if i == index]
            data["这次重写"] = issue or (
                "只写一句能直接发给对方的话，保留原意，别说出自己的私事和打算。"
            )
            output = await _generate("turn", system, data)
    if issue:
        log.warning("glory resident fact conflict after rewrite")
        for i, other in enumerate(view["actions"]):
            if other.get("decline") and other["target"] == action["target"]:
                return {"index": i, "text": other["text"]}
        if original and not _resident_conflict(view, action, original):
            return {"index": index, "text": original}
    if forbidden and original and not _discloses(original, forbidden):
        log.warning("glory using authored disclosure-safe line")
        return {"index": index, "text": original}
    log.warning("glory missing valid speech")
    raise RuntimeError("missing valid glory speech")


_PATTERNS = {
    "give": r"(?:笔|它).{0,5}(?:交|递|还|给|送).{0,3}我|(?:给|交给|递给)我.{0,3}笔|别.{0,4}(?:还|递|给).{0,3}(?:她|笔)|笔.{0,3}别还",
    "protect": r"(?:别|不要|不能|千万别|不敢|不许).{0,4}(?:关|退|断|开门|跑|走|拔)|危险|小心|当心|快.{0,2}重连|别信她",
    "test": r"验证|核对|对账|对照|试探|确认一下|试试她|删.{0,5}(?:字|句|看|试)|(?:问|查)问?她.{0,6}(?:刚|删)|(?:看|猜|知道).{0,5}删",
    "order": r"(?<!别)(?<!不要)点播|(?:点个|点一下|让她|叫她).{0,4}(?:比心|站|跳|起身|挥手|动作)|^/\d+",
    "pledge": r"暗号|保密|保证|答应|承诺|约好|说定|守信|我发.{0,5}你就|别(?:跟|让|告诉).{0,6}(?:说|知道|人|她)",
    "identity": r"我才是|我是真|我是.{0,3}(?:寞寞|主播|灰字)|她不是|你是谁|两个寞寞|身体.{0,3}是我的|我跟她不是",
    "delay": r"再等|等等|等一下|等一等|缓缓|别急|先别问|慢点|等会|拖住|岔开|再聊",
}


async def interpret(text, *, mode="local"):
    """Classify a suggestion, without declaring that the recipient believed or acted on it."""
    if mode == "local":
        compact = re.sub(r"\s", "", text)
        if re.search(r"(?:别|不要|不能|不许).{0,5}(?:交|还|给|递|送).{0,2}我", compact):
            return "other"
        return next(
            (tag for tag, pattern in _PATTERNS.items() if re.search(pattern, compact)),
            "other",
        )
    if mode != "model":
        raise ValueError("unknown glory mode")
    output = await _generate("intent", _INTENT, {"灰字": text})
    label = output.get("intent")
    if not isinstance(label, str) or label not in (*_PATTERNS, "other"):
        log.warning("glory invalid intent")
        raise RuntimeError("invalid glory intent")
    return label
