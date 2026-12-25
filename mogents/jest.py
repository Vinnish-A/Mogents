"""公屏上起哄、壮胆、拆台、看笑话、损她和骂人的话：先认出是哪一类，Monet 定升到第几级，
她再照这一级的写法把话拆回给他。别的级怎么写，她看不到。"""

import asyncio
import random
import re

from pydantic import BaseModel

from . import dialogue, grounding
from .critical import known_memes, present
from .monet_contract import context, display, rules, timing, world
from .questions import hide_solution

READ = (dialogue.DATA / "jest.md").read_text()
FORMAT = '只返回 JSON：{"under":"...","line":"..."}'
PICK = (dialogue.DATA / "jest_pick.md").read_text()
DRAFTS = '只返回 JSON：{"under":"...","drafts":["...","...","...","..."]}'
KINDS = ("日常", "看笑话", *rules.JESTS)


class Seen(BaseModel):
    """What the page saw him do while writing this line. Zero or empty: it did not happen."""

    took: int = 0  # seconds spent on it
    cuts: int = 0  # times he went back and deleted
    dropped: str = ""  # what he wrote on the public feed first and wiped
    away: int = 0  # seconds the page was hidden, lately
    lull: int = 0  # seconds the feed had been still
    alone: bool = False  # nothing has appeared on the feed since


async def read(room, text):
    """Only a clear answer counts. Without one the line is ordinary chat."""
    feed = [x["发言人"] + "：" + x["内容"] for x in room.feed]
    if feed and feed[-1] == "玩家：" + text:
        feed.pop()
    for _ in range(2):
        try:
            out = await dialogue.ask(READ, {"前面的公屏": feed, "观众的话": text}, timeout=7)
            if out.get("kind") not in KINDS:
                raise ValueError("invalid kind")
            return dict(kind=out["kind"], who=out.get("who") or "")
        except Exception as exc:
            dialogue.log.warning("jest unread node=%s error=%s", room.session.state.node, type(exc).__name__)
    return dict(kind="日常", who="")


def witnessed(seen):
    """What he really did, the most telling first."""
    out = {}
    if seen.dropped:
        out["dropped"] = f"他先打了一句“{seen.dropped}”，删掉了，换成这句发出来"
    if seen.away:
        out["away"] = f"他刚才把页面切走了{seen.away}秒，又切回来"
    if seen.cuts:
        spent = f"打了{seen.took}秒，" if seen.took else ""
        out["cuts"] = f"这句他{spent}中途删过{seen.cuts}遍"
    elif seen.took >= 15:
        out["took"] = f"这句他打了{seen.took}秒"
    if seen.lull >= 20:
        out["lull"] = f"公屏安静了{seen.lull}秒，他才打出这句"
    if seen.alone:
        out["alone"] = "他刚打完这句，公屏上没有一个人接"
    if seen.took:
        out.setdefault("took", f"这句他只打了{seen.took}秒就发出来了")
    return out


def so_far(room, text, seen):
    """What he has been doing tonight up to this line, by kind, in the order he did it."""
    out = {}
    last = room.jests[-1]["he"] if room.jests else ""
    since, before = [], ""
    for x in reversed(room.feed[:-1]):
        if x["发言人"] == "玩家":
            before = x["内容"]
            break
        since.append(x["发言人"])
    if times_out(room) > max((x["out"] for x in room.jests), default=0):
        return dict(back=f"他被你请出了直播间，自己又点了重新进入，回来又冲你来了一句“{text}”")
    if last and before == last:
        told = any(x["fact"] in ("alone", "lull") for x in room.jests)
        nobody = "" if told or set(since) - {"寞寞"} else "，观众里没有一个人接"
        if (gap := round(room.elapsed() - room.jests[-1]["t"])) >= 30:
            out["gap"] = f"他说完“{last}”{nobody}，隔了{gap}秒，又来了一句“{text}”"
        elif nobody:
            out["alone"] = f"他说完“{last}”{nobody}，他自己又往下说“{text}”"
    if seen.dropped:
        out["dropped"] = f"他先打的是“{seen.dropped}”，没发出去，自己删了，发出来的换成“{text}”"
    if seen.away:
        out["away"] = f"他切走页面{seen.away}秒，又自己切回来，说的是“{text}”"
    if seen.cuts > 1 and not seen.dropped:
        out["cuts"] = f"他打“{text}”这句，来回删了{seen.cuts}遍才发出来"
    return out


def times_out(room):
    return sum(room.session.state.kicks.values())


def clumsy(line, said, text, rung, words):
    if re.search(r"[，。,；;、！!…]" if rung == 3 else r"[，。,；;、！!…]| ", line):
        return "只写一整句，中间不用标点，结尾不带句号。"
    if len(line.replace(" ", "")) > (20 if rung == 3 else 16):
        return "太长了，压短些。"
    if re.search("梗|玩笑", line):
        return "别说“梗”“玩笑”，直接对他说。"
    if len(own := dialogue.core(text)) > 3 and own in dialogue.core(line):
        return "别重复他的原话。"
    if dialogue.repeated(line, said):
        return "这么说过他了，换一处下手。"
    if rung == 3 and re.search("原来|其实", line):
        return "别说穿，只把他做的那件事摆出来。"
    if rung == 3 and "隔了" in words and "刚" in line:
        return "他隔了好一会儿才说这句，别说成刚刚。"
    if rung == 3 and "隔了" in words and re.search("憋|(打|敲|写|想)了", line):
        return "他是隔了这么久才又开口，不是这句打了这么久。"
    his = [x for part in re.findall("“(.+?)”", words) for x in part.split()]
    if rung == 3 and not any(x[i : i + 2] in line for x in his for i in range(max(1, len(x) - 1))):
        return "他认不出你说的是哪件事，把他话里的词带上。"
    return ""


def tidy(line):
    return dialogue.unbracket(line.strip()).rstrip("。.")


async def drafts(system, data):
    """Several goes at once: one alone tends to turn the same phrase over and over."""
    outs = await asyncio.gather(*(dialogue.ask(system, data, 9, speech=True) for _ in range(3)))
    return list(dict.fromkeys(tidy(x) for out in outs for x in out["drafts"]))


async def sharpest(words, said, lines, bad):
    """The one he recognises himself in at once and cannot shrug off."""
    lines = [x for x in lines if not bad(x)] or lines[:1]
    data = {"他刚做的事": words, "今晚已经说过的": said, "备选": {str(i): x for i, x in enumerate(lines)}}
    out = await dialogue.ask(PICK, data, timeout=5)
    return lines[int(out["pick"])]


async def answer(room, rung, text, seen):
    """Returns her line, the fact she aimed at and, when she could not say one, why."""
    s = room.session
    if s.state.node in timing.ABSENT:
        return "", "", ""  # 她人在门外，公屏上一个字不打
    style = s.script.tables["jest"]
    ctx = context(s, "寞寞", "public", history_limit=0)
    tone = style[s.stage()["act"]] + "\n" + style["写法"]
    system = "\n\n".join((ctx["card"], style[str(rung)], tone, DRAFTS if rung == 3 else FORMAT))
    said = [x["you"] for x in room.jests if x["you"]]
    codes = world(s.seed)
    data = {"他今晚先后说过的": [hide_solution(x["he"], *codes) for x in room.jests], "你今晚对他说过的": said}
    if memes := known_memes(text):
        data["可能用到的梗"] = memes
    fact = words = ""
    used = {x["fact"] for x in room.jests}
    if rung == 2:
        if not (facts := witnessed(seen)):
            return "", "", ""
        # 换一处说：没人接他，一晚上说一次就够
        fact, words = next((x for x in facts.items() if x[0] not in used), next(iter(facts.items())))
        data["你看见的"] = hide_solution(words, *codes)
    elif rung == 3:
        facts = so_far(room, text, seen)
        # 前后两句连着看总是有的，留到没有别的事可说时用
        fresh = [x for x in facts.items() if x[0] not in used]
        fact, words = random.choice(fresh or [("before", f"他刚说完“{room.jests[-1]['he']}”，接着又换成“{text}”")])
        data["他刚做的事"] = hide_solution(words, *codes)
        data["旁人会笑他"] = random.choice(style["3:" + fact].split("\n"))
    data["观众的话"] = hide_solution(text, *codes)
    dialogue.log.info("jest rung=%s fact=%s", rung, fact)
    basis = grounding.plan(s, "寞寞", "public", text, None, "")
    failure = ""
    rewritten = False

    def barred(line):
        return (
            dialogue.unusable(line, s, asked=text)
            or dialogue.private_issue(room, "寞寞", line, text)
            or grounding.conflict("寞寞", basis, line)
        )

    def awkward(line):
        return clumsy(line, said, text, rung, words)

    for _ in range(4):
        try:
            if rung == 3:
                lines = await drafts(system, data)
                line = await sharpest(data["他刚做的事"], said, lines, lambda x: barred(x) or awkward(x))
            else:
                line = tidy((await dialogue.ask(system, data, 12, speech=True))["line"])
        except Exception as exc:
            failure = type(exc).__name__
            dialogue.log.warning("jest unanswered rung=%s error=%s", rung, failure)
            continue
        if issue := barred(line):
            failure = "validation"
        elif not rewritten and (issue := awkward(line)):
            rewritten = True
        if issue:
            data["重写"] = dict(上次=line, 原因=issue)
            continue
        display(s, ctx, line)
        return line, fact, ""
    return "", fact, failure
