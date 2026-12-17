"""One bounded classification per utterance. No story mutations here."""

import asyncio
import json
import re
import unicodedata

from . import dialogue
from .monet_contract import context, rules, timing

OPTIONS = json.loads((dialogue.DATA / "critical.json").read_text())
MEMES = json.loads((dialogue.DATA / "memes.json").read_text())
PROMPTS = OPTIONS["prompts"]
HINTS = OPTIONS["hints"]
WEIGHTY = re.compile(
    r"^(honest|report_shadow|remember_|lie_|appeal_|warm_|cold_|together_|panic|open_door|next_|callout_|thousand_)"
)
# Laughter, digits, a lone interjection or question marks on the public feed: nobody owes that an answer.
NOISE = re.compile(r"[\s\d6６哈呵嘿嘻草?？!！。.…~～]+")


def understanding(session, text, choice):
    labels = session.script.tables["speech_decisions"]
    hints = {}
    for word in sorted(MEMES, key=len, reverse=True):
        if (
            not word.startswith("_")
            and word in text
            and (len(word) > 1 or word == text)
            and not any(word in w for w in hints)
        ):
            hints[word] = MEMES[word]
    result = {"意图": labels.get(choice, choice or "日常交谈")}
    if choice in ("propose_signal", "codeword"):
        result.update(
            发送者="玩家",
            执行退网的人="被呼叫的观众",
            主播="旁听，只知道公屏有人在传暗号",
        )
    if hints:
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


async def classify(data, *, room=None, speaker="", timeout=2.4):
    """Read the player's line. With a room, the speaker also answers it in the same call."""
    system = PROMPTS["stay" if "accept_high" in data["选项"] else "system"]
    if "open_door" in data["选项"]:
        system += PROMPTS["door"]
    if "pact" in data["选项"]:
        system += PROMPTS["agreement"]
    if "pact" in data["选项"] or "propose_signal" in data["选项"]:
        system += PROMPTS["quotation"]
    if "throw_object" in data["选项"]:
        system = PROMPTS["tap"]
    if "offence" in data["选项"]:
        system += PROMPTS["public"]
    if "附加人物" in data:
        system += PROMPTS["people"]
    if room is not None:
        options = data["选项"]
        channel = data["频道"]
        # Thinking pays where one reading moves the plot: the seat, the box, evidence in DMs.
        # Act IV persuasion reads as well without it (bench, 12-17) and thinking there ran past the time limit.
        weighty = channel in ("tablemate", "qbox") or (
            channel.startswith("dm:")
            and room.session.stage()["act"] != "IV"
            and any(WEIGHTY.match(k) for k in options)
        )
        return await dialogue.understand(
            room, speaker, channel, data["玩家的话"], system, data,
            [h for k, h in HINTS.items() if k in options], "low" if weighty else None,
        )
    return await dialogue.ask(system, data, timeout=timeout)


def present(room):
    """Residents still in the room who could pick up a line on the public feed."""
    s = room.session
    stage = s.stage()
    return [
        a
        for a in rules.RESIDENTS
        if s.state.values.get("state" + a) not in ("dead", "closed")
        and a not in room.exited
        and not (a == "芝士焗饭" and stage["node"] in ("borrowed", "taken"))
        and not (a == "27" and s.state.values.get("split") and stage["act"] in ("II", "III", "IV"))
    ]


async def decide(room, actor, channel, text, events, *, paid=False):
    s = room.session
    stage = s.stage()
    node = stage["node"]
    options = {}
    info = {}

    def add(group, allowed=None):
        options.update(
            {k: v for k, v in OPTIONS[group].items() if allowed is None or k in allowed}
        )

    stay = channel == "tablemate" and "evade" in stage["choices"]
    signal = channel == "public" and node in ("pen", "lit", "called", "ready")
    if paid:
        if node == "tapping":
            add("tap")
            info["点播"] = PROMPTS["点播"]
        else:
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
        if channel == "qbox":
            allowed = (
                set(events)
                | set(context(s, actor, channel, 0)["intents"])
                | set(timing.QUESTIONS)
            )
            if stage["act"] == "I":
                allowed.update(timing.REPLAYS)
            add("box", allowed | {"zero"})
            info["上次追问"] = room.probe
            info["附加字段"] = PROMPTS["附加字段"]
        if channel == "public":
            add("public", set(events) | {"quote"})
            if "offence" in options:
                options["casual"] = PROMPTS["casual"]
                options["concern"] = PROMPTS["concern"]
            options["farewell"] = PROMPTS["farewell"]
            info["称呼"] = PROMPTS["称呼"]
            if "meme" in options:
                info["玩笑参考，使用不一定是刷梗"] = {
                    k: v for k, v in MEMES.items() if not k.startswith("_")
                }
        if node == "welcome" and channel in ("public", "dm:芝士焗饭"):
            add("greet")
            info["寒暄背景"] = PROMPTS["rules_greet"]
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
                add("compare", set(stage["choices"]) | {"honest", "report_shadow"})
            if stage["act"] in ("II", "III", "IV"):
                for e in timing.available_clips(s, actor):
                    key = s.script.events[e].record
                    options[key] = OPTIONS["clips"][key]
                info["回放核对"] = PROMPTS["clip"]
            if stage["act"] == "IV":
                info["私聊附加字段"] = PROMPTS["私聊附加字段"]
        if channel in ("public", "qbox") and stage["act"] == "IV":
            info["附加人物"] = True
        info["常驻"] = list(rules.RESIDENTS)
    if channel == "public" and not paid and stage["act"] == "I":
        add("signal", {"propose_signal"})
    if not options or not text:
        return {}
    history = [
        {k: x["line"][k] for k in ("actor", "text") if k in x["line"]}
        for x in s.dialogue
        if x["line"]["channel"] == channel
    ][-3:]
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
        本轮提问=[] if paid else prompts,
        最近对话=[] if paid else history,
        **info,
        选项=options,
        玩家的话=text,
    )
    if not paid and channel == "public" and actor == "寞寞" and stage["act"] in ("I", "II", "III"):
        cast = s.script.tables["cast"]
        data["谁接"] = {"寞寞": "主播本人", **{a: cast[a] for a in present(room)}}
    # Only the public feed: in a DM or the box a lone "？" reacts to the last line and wants an answer.
    if not paid and channel == "public" and NOISE.fullmatch(text.strip()):
        dialogue.pass_on(room, actor, channel, text)
        return {}
    # A paid order gets a performance, not a line; everything else is answered in the same call.
    answer = {} if paid else dict(room=room, speaker=actor)
    try:
        async with asyncio.timeout(2.4 if paid else 10):
            result = await classify(data, **answer)
        if not isinstance(result, dict) or result.get("choice") not in (
            *options,
            "none",
        ):
            raise ValueError("invalid choice")
        if answer and result["choice"] == "accept_high":
            # Staying for good ends the run. The focused reader, without the
            # speaker's own knowledge, must read it the same way.
            draft, room.draft = room.draft, None
            second = await classify(data, timeout=4)
            if isinstance(second, dict) and second.get("choice") == result["choice"]:
                room.draft = draft
            else:
                result = second if isinstance(second, dict) and second.get("choice") in (*options, "none") else {"choice": "none"}
    except Exception as exc:
        dialogue.log.warning(
            "classification unavailable node=%s error=%s", node, type(exc).__name__
        )
        return {"choice": "clarify" if stay else "signal" if signal else ""}
    choice = result["choice"]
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
            return {"choice": "clarify"}
        return {"choice": choice}
    if paid and node == "tapping":
        target = result.get("target", "")
        if not isinstance(target, str) or len(target) > 20:
            target = ""
        if choice == "drink":
            target = "杯子"
        if choice == "throw_pen" and target != "笔":
            choice = "throw_object" if target else "unknown"
        return dict(
            choice=choice if choice in OPTIONS["tap"] else "unknown",
            target=target,
            stretch=result.get("stretch") is True,
        )
    if choice == "open_door" and (
        result.get("confidence") != "high" or result.get("directive") is not True
    ):
        return {}
    if choice == "pact":
        word = result.get("word")
        instruction = result.get("instruction")
        if (
            result.get("confidence") != "high"
            or result.get("action") != "exit"
            or not isinstance(instruction, str)
            or not instruction.strip()
            or instruction not in text
            or instruction == word
            or not isinstance(word, str)
            or not word.strip()
            or word not in text
        ):
            return {"choice": "discuss"}
    names = result.get("names")
    return dict(
        choice="" if choice == "none" else choice,
        word=result.get("word") if choice == "pact" else "",
        names=[a for a in rules.RESIDENTS if isinstance(names, list) and a in names],
        address=next((a for a in rules.RESIDENTS if a == result.get("address")), ""),
        **{k: result.get(k) is True for k in ("comfort", "attack", "callout")},
    )
