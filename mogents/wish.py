"""常驻自己拿主意：每人心里有一件想办成的事，出了新动静，他自己决定要不要动。

Whether he may move at all is settled here, in code; what he does and says is the model's.
The thinking runs outside the room lock, so it never makes the player wait."""

import asyncio
import logging
import re

from . import dialogue
from .monet_contract import rooms, rules, timing

log = logging.getLogger("mogents")
FIRST = 12  # 她坐回来以后，过几秒才有人动
GAP = 22  # 两个人先后动，中间隔几秒
OWN = 45  # 同一个人两次动，中间隔几秒
HUSH = 9  # 玩家刚跟谁说完话，等一等
CHAT = 25  # 玩家正跟他聊着，不插新话头
CHASE = 200  # 私聊发出去没人理，过这么久才肯换一招再来
IDLE = 60  # 玩家这么久没说话，本身就是动静
POLL = 6  # 网页隔几秒来取一次
WHERE = {"私聊": "dm", "公屏": "public", "提问箱": "qbox"}
WISH = (dialogue.DATA / "wish.md").read_text()


def free(room):
    """还没办成、也没死心、还说得了话的人。"""
    s = room.session
    if s.state.node != "negotiate" or s.state.away:
        return []
    return [
        a for a in rules.RESIDENTS
        if a not in s.state.bound and a not in room.exited and timing.private_open(s, a)
    ]


def spoke(room):
    """玩家上一次说话是第几条记录。"""
    return max((r["at"] for r in room.session.dialogue if "actor" not in r["line"]), default=0)


def seen(room, actor):
    """他亲眼看得见的：公屏、提问箱，还有他跟玩家的私聊。"""
    codes = dialogue.world(room.session.seed)
    for row in room.session.dialogue:
        x, at = row["line"], row["at"]
        if x["channel"] not in ("public", "qbox", "dm:" + actor):
            continue
        who = x.get("actor", "玩家")
        text = dialogue.hide_solution(x["text"], *codes)
        if x["channel"] == "qbox":
            who = "寞寞的回答" if who == "提问箱" else "有人匿名问"
            if at in room.posted:
                text = f"（有人匿名问：{room.posted[at]}）{text}"
        where = {"public": "公屏", "qbox": "提问箱"}.get(x["channel"], "你跟玩家的私聊")
        yield at, x["channel"], who, f"{where} {'你自己' if who == actor else who}：{text}"


def news(room, actor):
    since = room.weighed.get(actor, 0)
    fresh = [t for at, channel, who, t in seen(room, actor)
             if at > since and who != actor and not channel.startswith("dm:")]
    if room.elapsed() - max(room.spoken_at, room.idled.get(actor, room.back_at)) >= IDLE:
        fresh.append("（玩家好一阵没说话了）")
    return fresh


def ignored(room, actor):
    """他上一次私聊，玩家还没回。"""
    last = room.tried.get(actor, [])[-1:]
    return bool(last and last[0]["在哪"] == "私聊" and not answered(room, actor, last[0]))


def answered(room, actor, attempt):
    return any(
        x["at"] > attempt["at"] and x["line"]["channel"] == "dm:" + actor and not x["line"].get("actor")
        for x in room.session.dialogue
    )


def next_up(room):
    now = room.elapsed()
    if spoke(room) != room.spoken_row:
        room.spoken_row, room.spoken_at = spoke(room), now
    people = free(room)
    if not people or now - room.back_at < FIRST or now - room.moved_at < GAP or now - room.spoken_at < HUSH:
        return None
    ready = []
    for a in people:
        last = room.tried.get(a, [])[-1:]
        quiet = now - (last[0]["秒"] if last else -999)
        if quiet < (CHASE if ignored(room, a) else OWN) or now - room.chatted.get("dm:" + a, -999) < CHAT:
            continue
        if news(room, a):
            ready.append((room.weighed_at.get(a, -1), a))
    return min(ready)[1] if ready else None


def moves(room, actor):
    """只记录还没在哪儿开过口。曾经用过的渠道也能继续用。"""
    used = {row["在哪"] for row in room.tried.get(actor, [])}
    return [where for where in WHERE if where not in used]


async def weigh(room, actor):
    s, t = room.session, room.session.script.tables
    since = room.weighed.get(actor, 0)
    fresh = news(room, actor)
    room.weighed[actor] = len(s.records)
    room.weighed_at[actor] = room.idled[actor] = room.elapsed()
    ctx = dialogue.context(s, actor, "dm:" + actor, history_limit=0)
    system = dialogue.speech_prompt("\n".join((ctx["card"], t["cast"]["称呼"] + t["cast"].get(actor, ""), WISH)))
    rows = [line for at, channel, who, line in seen(room, actor)
            if at <= since or channel.startswith("dm:") or who == actor]
    data = dict(
        你想办成的事=t["wish"][actor],
        **rules.speech_context(s, actor, "dm:" + actor),
        你还没试过的法子=moves(room, actor),
        你试过的=[
            dict(做了什么=line, 玩家理你没有=(
                "不知道" if x["在哪"] != "私聊" else "理了" if answered(room, actor, x) else "没理"
            ))
            for x, line in zip(room.tried.get(actor, []), room.did(actor, "dm:" + actor))
        ],
        先前=rows[-16:],
        新动静=fresh,
    )
    out = await dialogue.ask(system, data, 20, speech=True, effort="low")
    where, line = WHERE.get(out.get("do")), str(out.get("line") or "").strip()
    log.info("wish actor=%s do=%s", actor, where or "wait")
    if not where or not line or not dialogue.acceptable(line, s):
        return None
    return dict(where=where, line=line)


async def voice(room, actor, plan):
    """拿定了主意，再用他平时的口气说出来；过的是跟平常回话一样的几道关。"""
    if plan["where"] == "qbox":
        question = plan["line"].split("\n")[0]
        answer = await dialogue.speak(room, "提问箱", "qbox", message=question, record=False,
                                        task=f"箱子里刚有人匿名问：「{question}」。就答这一句，他没问笔，你就不提笔。" if "笔" not in question else "")
        return dict(plan, line=question, answer=answer["line"]) if answer["line"] else None
    task = "这话会发到公屏，寞寞也看得见。" if plan["where"] == "public" else "这条私聊只发给他本人。"
    out = await dialogue.speak(
        room, actor, "public" if plan["where"] == "public" else "dm:" + actor, message="", record=False, split=True,
        task=f"{task}这是你还没发出去的草稿：“{plan['line']}”\n想想自己记错了没有，尤其是人名、谁说过什么和事情的先后。把你真正想说的话写清楚。",
    )
    return dict(plan, line=out["line"]) if out["line"] and not out.get("failure") else None


def act(room, actor, plan):
    s, line, where = room.session, plan["line"], plan["where"]
    if where == "dm":
        room.push(actor, line)
    elif where == "public":
        for text in line.split("\n"):
            s.apply(None, dict(actor=actor, channel="public", text=text))
            room.followups.append(dict(speaker=actor, channel="public", text=text, at=len(s.dialogue), own=True))
    else:
        s.apply(None, dict(actor="提问箱", channel="qbox", text=plan["answer"]))
        room.posted[len(s.records)] = line
        room.followups.append(dict(
            speaker="提问箱", channel="qbox", question=line, text=plan["answer"], at=len(s.dialogue), posted=True))
    room.moved_at = room.elapsed()
    room.tried.setdefault(actor, []).append(dict(
        在哪={v: k for k, v in WHERE.items()}[where], 话=re.sub(r"\n+", " ", line),
        at=len(s.records), 秒=room.elapsed()))


async def step(room, actor):
    try:
        session, chatted = room.session, room.chatted.get("dm:" + actor)
        plan = await weigh(room, actor)
        plan = plan and await voice(room, actor, plan)
        if not plan:
            return
        async with room.lock:
            # 想的这几秒里，场面变了，或者玩家正好来找他了，这句就咽回去
            if rooms.get(room.sid) is room and room.session is session and actor in free(room) and (
                room.chatted.get("dm:" + actor) == chatted
            ):
                act(room, actor, plan)
    except Exception as exc:
        log.warning("wish failed actor=%s error=%s", actor, type(exc).__name__)
    finally:
        room.stirring = None


def stir(room):
    if room.stirring is None and (actor := next_up(room)):
        room.stirring = asyncio.create_task(step(room, actor))
