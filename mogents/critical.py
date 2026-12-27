"""One bounded classification per utterance. No story mutations here."""

import asyncio
import json
import re
import unicodedata

from . import dialogue, grounding
from .monet_contract import context, knowledge, rules, timing

OPTIONS = json.loads((dialogue.DATA / "critical.json").read_text())
MEMES = json.loads((dialogue.DATA / "memes.json").read_text())
PROMPTS = OPTIONS["prompts"]
HINTS = OPTIONS["hints"]
# Laughter, digits, a lone interjection or question marks on the public feed: nobody owes that an answer.
NOISE = re.compile(r"[\s\d6６哈呵嘿嘻草?？!！。.…~～]+")


# 模型没判出来时，开头就摆明了不留的话照样算拒绝：不能把“不留”当成默认答应。
REFUSAL = re.compile(
    r"我?(?:才)?(?:不(?:留|要|行|好|了|愿意|同意|答应|可能|想?(?:留下来?|留|当|做|陪你?)(?:你的?)?(?:同桌)?)|"
    r"拒绝|休想|做梦|别想|没门|滚|走了|要走了?|先走了)(?:你|啊|呢|的|了|吧)?"
)


def known_memes(text):
    """The lexicon only helps to follow him. A hit judges nothing."""
    hints = {}
    for word in sorted(MEMES, key=len, reverse=True):
        if (
            not word.startswith("_")
            and word in text
            and (len(word) > 1 or word == text)
            and not any(word in w for w in hints)
        ):
            hints[word] = MEMES[word]
    return hints


def understanding(session, text, choice):
    labels = session.script.tables["speech_decisions"]
    result = {"意图": labels.get(choice, choice or "日常交谈")}
    if choice in ("propose_signal", "codeword"):
        result.update(
            发送者="玩家",
            执行退网的人="被呼叫的观众",
            主播="旁听，只知道公屏有人在传暗号",
        )
    if hints := known_memes(text):
        result["可能用到的梗"] = hints
    return result


def literal(text, words):
    def trim(value):
        value = value.strip()
        while value and (
            unicodedata.category(value[-1]).startswith("P") or value[-1] in "~～"
        ):
            value = value[:-1].rstrip()
        return value

    token = trim(text)
    return next((w for w in words if token and trim(w) == token), "")


def unheard(text):
    first = re.split(r"[\s，。,.!！~～…、；;]+", text.strip(), maxsplit=1)[0]
    return "refuse" if REFUSAL.fullmatch(first) else "clarify"


async def classify(data, *, room=None, speaker="", timeout=10):
    """Read the player's line. With a room, the speaker also answers it in the same call."""
    system = PROMPTS["stay" if "accept_high" in data["选项"] else "system"]
    if data["频道"].startswith("dm:") and data["最近对话"]:
        system += "\n" + PROMPTS["接话"]
    if any(k.startswith("recall:") for k in data["选项"]):
        system += PROMPTS["recall"]
    if "open_door" in data["选项"]:
        system += PROMPTS["door"]
    if "pact" in data["选项"]:
        system += PROMPTS["agreement"]
    if "pact" in data["选项"] or "propose_signal" in data["选项"]:
        system += PROMPTS["quotation"]
    if "附加人物" in data:
        system += PROMPTS["people"]
    if room is not None:
        options = data["选项"]
        channel = data["频道"]
        if channel == "qbox":
            # 提问箱先读匿名问题。回放、证据和额度落账以后才按新状态拟答。
            card = context(room.session, speaker, channel, history_limit=0)["card"]
            return await dialogue.ask("\n".join((card, PROMPTS["读提问"], system)), data, timeout=14)
        if "27的私事" in data or speaker in rules.RESIDENTS or grounding.requires_plan(channel, data["玩家的话"]):
            # A fact-bearing turn must be decided before any prose is drafted.
            return await dialogue.ask(system, data, timeout=14)
        weighty = channel == "tablemate"
        return await dialogue.understand(
            room, speaker, channel, data["玩家的话"], system, data,
            [h for k, h in HINTS.items() if k in options], "low" if weighty else None,
        )
    return await dialogue.ask(system, data, timeout=timeout)


def rang(room, heard_scream=False):
    """最后变成尖叫的那个鸡叫视频放过没有。它在第一次休息铃之后才放。"""
    s = room.session
    if s.state.node == "rooster":
        return heard_scream and room.view()["not_before"] == 0
    return "rooster" in s.state.visited


def present(room):
    """Residents still in the room who could pick up a line on the public feed."""
    s = room.session
    stage = s.stage()
    return [
        a
        for a in rules.RESIDENTS
        if s.state.values.get("state" + a) not in ("dead", "closed")
        and a not in room.exited
        and not (a == "芝士焗饭" and stage["node"] in timing.OFFLINE)
        and not (a == "27" and s.state.values.get("split") and stage["act"] in ("II", "III", "IV"))
    ]


async def decide(room, actor, channel, text, events, *, paid=False, heard_scream=False):
    s = room.session
    stage = s.stage()
    node = stage["node"]
    replays = {}
    options = {}
    info = {}

    def add(group, allowed=None):
        options.update(
            {k: v for k, v in OPTIONS[group].items() if allowed is None or k in allowed}
        )

    stay = channel == "tablemate" and "evade" in stage["choices"]
    signal = channel == "public" and node in ("pen", "lit", "called", "ready")
    # 手机是第一幕最后一拍，等下一次铃响时仍能追问刚才的尖叫。
    heard = channel in ("public", "qbox") and not paid and rang(room, heard_scream)
    recent_sound = heard and (stage["act"] == "I" or node == "visitor")
    if paid:
        options["stretch"] = PROMPTS["stretch"]
    elif stay:
        info["规则"] = PROMPTS["规则"]
        add("stay")
        add("signal", {"propose_signal"})
        if not text:
            return {"choice": "evade"}
    elif signal:
        add("signal")
        info["场景"] = (
            "公屏里点名夜航、27、小满或芝士再求救仍是呼救。名字是呼救对象，不是玩家名。"
        )
    elif channel.startswith("replay:"):
        add("replay", ["dm_" + channel.split(":")[1]])
    else:
        add("privacy")
        if channel == "tablemate":
            add("early")
        if channel == "qbox":
            replays = timing.box_replays(s)
            allowed = (set(events) - set(timing.TRIAL_EVENTS)) | set(replays)
            allowed.update(context(s, actor, channel, 0)["intents"])
            allowed.update(timing.QUESTIONS)
            if heard:
                allowed.add("last_sound")
                if recent_sound:
                    allowed |= {"sound", "startled"}
            add("box", allowed | {"zero", "listed"})
            info["你管理的回放"] = rules.replay_access(s, actor)
            info["本幕"] = stage["act"]
            if quotes := knowledge.earlier_broadcasts(s):
                info["哪天的弹幕提到了哪次直播"] = quotes
            info["上次追问"] = room.probe
            info["附加字段"] = PROMPTS["附加字段"]
        if channel == "public":
            add("public", set(events) | {"quote"} | ({"ask_sound", "scared"} if recent_sound else set()))
            options["farewell"] = PROMPTS["farewell"]
            info["称呼"] = PROMPTS["称呼"]
            info["附加字段"] = PROMPTS["公屏附加字段"]
        if node in (*timing.GREETING, "hello", "welcome") and channel in ("public", "dm:芝士焗饭"):
            add("greet")
            info["寒暄背景"] = PROMPTS["rules_greet"]
        for topic in knowledge.recollections(s, actor, channel, text):
            # Asking what is in the cup does not ask for the origin of a habit.
            if topic == "cocoa" and not re.search(
                r"以前|小时候|从小|当年|过去|原来|当初|怎么|为啥|为什么|为何|原因|来历|习惯|谁|妈妈|你妈|从哪|什么时候开始|啥时候开始", text
            ):
                continue
            options["recall:" + topic] = OPTIONS["recollections"][topic]
        if channel.startswith("dm:"):
            add("pact")
            add(
                "private", {"quote", "night_greeting"} if actor == "夜航" else {"quote"}
            )
            info["立约核验"] = PROMPTS["立约核验"]

            add(
                "private",
                set(events) | set(timing.APPEALS.get(actor, ())) | {"warn", "where"},
            )
            if actor == "27":
                observations = {"honest", "report_shadow"}
                available = {k for k in observations if timing.observation(s, k)}
                add("compare", (set(stage["choices"]) - observations) | available)
            if stage["act"] in ("II", "III", "IV"):
                for e in timing.available_clips(s, actor):
                    key = s.script.events[e].record
                    options[key] = OPTIONS["clips"][key]
                info["回放核对"] = PROMPTS["clip"]
            if stage["act"] == "IV":
                # 只给本局已公开、当前收信人能核对的主题。原文由证据核验取回。
                lookups = {
                    "qa:" + e.record: OPTIONS["box_lookup"][e.record]
                    for name in events
                    if (e := s.script.events[name]).verify == "qa" and e.source == channel
                }
                # 已经核实的旧话仍然可能是这次谈的主题。否则只剩下一条
                # 能得分的选项时，模型容易把重提旧笔当作谈到了门。
                for key in knowledge.checked(s, channel):
                    if key in s.state.qa and key in OPTIONS["box_lookup"]:
                        lookups["qa:" + key] = OPTIONS["box_lookup"][key]
                if lookups:
                    options.update(lookups)
                    info["提问箱核对"] = PROMPTS["lookup"]
                    info["你能核对的原话"] = {k: s.state.qa[k[3:]] for k in lookups}
                info["私聊附加字段"] = PROMPTS["私聊附加字段"]
        if channel in ("public", "qbox") and stage["act"] == "IV":
            if channel == "qbox":
                info["打听谁"] = PROMPTS["打听谁"]
            else:
                info["附加人物"] = True
                if "name_27" in events:
                    info["27的私事"] = PROMPTS["27的私事"]
        info["常驻"] = list(rules.RESIDENTS)
    if channel in ("public", "qbox") and not paid and stage["act"] == "I":
        if channel == "public":
            add("signal", {"propose_signal"})
    if recent_sound:
        info["不久前"] = PROMPTS["怪叫"]
    if not options or not text:
        return {}
    history = [
        {k: x["line"][k] for k in ("actor", "text") if k in x["line"]}
        for x in s.dialogue
        if x["line"]["channel"] == channel
    ][-12:]
    if actor == "27" and "honest" in options:
        info["核对背景"] = PROMPTS["核对背景"]
    prompts = [
        x.text
        for x in s.script.beats[node].examples
        if x.channel == channel and not x.intent and not x.qa
    ]
    data = dict(
        发送者="玩家",
        接收者=actor,
        频道=channel,
        当前场景=node,
        # 演出回执之前这些话里有的还没发，不能提前拿来判断玩家在回应谁。
        本轮提问=[] if paid or stage["active"] else prompts,
        **info,
        选项=options,
        最近对话=[] if paid else history,
        玩家的话=text,
    )
    if not paid:
        data.update(dialogue.visible_now(room, actor, channel))
    if not paid and channel == "public" and actor == "寞寞" and stage["act"] in ("I", "II", "III"):
        cast = s.script.tables["cast"]
        data["谁接"] = {"寞寞": "主播本人", **{a: cast[a] for a in present(room)}}
    # Only the public feed: in a DM or the box a lone "？" reacts to the last line and wants an answer.
    if not paid and channel == "public" and NOISE.fullmatch(text.strip()):
        dialogue.pass_on(room, actor, channel, text)
        return {}
    # Paid orders have their own route. Evidence questions are classified before speech.
    answer = {} if paid else dict(room=room, speaker=actor)
    try:
        async with asyncio.timeout(10 if paid else 16):
            result = await classify(data, **answer)
        if not isinstance(result, dict) or result.get("choice") not in (
            *options,
            "none",
        ):
            raise ValueError("invalid choice: %r" % (result.get("choice") if isinstance(result, dict) else result,))
        if answer and result["choice"] == "accept_high":
            # Staying for good ends the run. The focused reader, without the
            # speaker's own knowledge, must read it the same way.
            draft, room.draft = room.draft, None
            second = await classify(data, timeout=8)
            if isinstance(second, dict) and second.get("choice") == result["choice"]:
                room.draft = draft
            else:
                result = second if isinstance(second, dict) and second.get("choice") in (*options, "none") else {"choice": "none"}
    except Exception as exc:
        dialogue.log.warning(
            "classification unavailable node=%s error=%s %s", node, type(exc).__name__, exc
        )
        if channel == "qbox" or grounding.requires_plan(channel, text):
            return {"failure": type(exc).__name__}
        plain = unheard(text) if stay else "signal" if signal else ""
        if channel == "tablemate" and unheard(text) == "refuse":
            plain = "refuse"
        return {"choice": plain}
    choice = replays.get(result["choice"], result["choice"])
    if choice.startswith("recall:"):
        room.draft = None
        return {"choice": "", "recollection": choice.removeprefix("recall:")}
    # 问她下一个去找谁，或者说不是他，都不等于告诉他下一个就是他。
    if choice == "next_夜航" and (
        re.search(r"(?:去|找|轮到|下一个).{0,4}(?:哪|谁)", text)
        and not re.search(r"(?:是|轮|收|找|抓|到|剩)你", text)
        or re.search(r"(?<!是)(?:不是|不会是|轮不到|不会找|不找)(?:你|夜航)(?!吗|么|？|\?)", text)
    ):
        return {}
    if choice == "propose_signal":
        word = result.get("word")
        return {
            "choice": "evade" if stay else choice,
            "topic": choice,
            "word": word
            if isinstance(word, str) and word.strip() and word in text
            else "",
        }
    if stay:
        if choice == "accept_high":
            return {"choice": "accept"}
        if choice in ("unsure", "none"):
            return {"choice": unheard(text)}
        return {"choice": choice}
    if choice == "open_door" and (
        result.get("confidence") != "high" or result.get("directive") is not True
    ):
        return {}
    # 只喊大家快走不算说漏。话里得有怎么走、怎么送她走。
    if choice == "plan" and not re.search("信号|暗号|救我|一起|同时|到时|待会|等我|笔|第.?[0零]天|进去|进楼|进门|送走|送她|送回|还给", text):
        choice = "none"
    if choice == "pact":
        word = result.get("word")
        if (
            result.get("confidence") == "low"
            or result.get("action") != "exit"
            or not isinstance(word, str)
            or not word.strip()
            or word not in text
        ):
            return {"choice": "discuss", "misheard": True}
    names = result.get("names")
    if channel == "qbox":
        # 指代由她判断。涉及别人受罚，必须在这条匿名问题里找得到她引用的原话。
        about = result.get("about")
        names = [
            person for person, quote in about.items()
            if isinstance(quote, str) and quote.strip() and quote in text
        ] if isinstance(about, dict) else []
    cited = result.get("citations")
    disclosed = result.get("exposed27")
    # A link to a real line in this window, not another source of facts or a story choice.
    link = {}
    if channel.startswith("dm:") and history:
        relation, index = result.get("relation"), result.get("reply_to")
        if relation == "new":
            link["话题"] = "对方另起了话题"
        elif relation in ("answer", "follow") and type(index) is int and 1 <= index <= len(history):
            row = history[index - 1]
            link["这句接的是"] = {"谁": row.get("actor") or "玩家", "原话": row["text"]}
            link["话题"] = "他在回答或补充" if relation == "answer" else "他在接着问"
    return dict(
        **({"link": link} if link else {}),
        exposed27=channel == "public" and "name_27" in events and isinstance(disclosed, str) and bool(disclosed.strip()) and disclosed in text,
        citations=[k for k in options if k.startswith("qa:") and isinstance(cited, list) and k in cited],
        choice="" if choice == "none" else choice,
        word=result.get("word") if choice == "pact" else "",
        names=[a for a in rules.RESIDENTS if isinstance(names, list) and a in names],
        address=next((a for a in rules.RESIDENTS if a == result.get("address")), ""),
        **{k: result.get(k) is True for k in ("comfort", "attack", "callout", "truth", "seen")},
    )
