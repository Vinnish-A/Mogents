import asyncio
import secrets
import time

from fastapi import APIRouter
from pydantic import BaseModel, Field

from scripts.momo import timing

from . import dialogue, regs, stage_routes, storage
from .monet_contract import rooms, script
from .turns import Step, play

router = APIRouter()


async def reap_sessions():
    while True:
        await asyncio.sleep(300)
        for sid, current in list(rooms.items()):
            if not current.lock.locked() and time.monotonic() - current.seen > 6 * 3600:
                del rooms[sid]


class SessionRequest(BaseModel):
    sid: str = Field(
        default_factory=lambda: secrets.token_urlsafe(12),
        pattern=r"^[A-Za-z0-9_-]{8,48}$",
    )


@router.post("/api/session")
async def new_session(request: SessionRequest | None = None):
    sid = (request or SessionRequest()).sid
    async with stage_routes.locked(sid) as current:
        return dict(sid=sid, stage=current.view())


class NameRequest(BaseModel):
    name: str
    sid: str = ""


@router.post("/api/name")
async def name(request: NameRequest):
    result = await stage_routes.review_nickname(request.name, sid=request.sid)
    storage.note_verdict(request.name, result)
    return result


def create_router(*, record, memes, on_name):
    script()
    storage.record = record
    storage.memes = memes
    storage.note_verdict = on_name
    routes = APIRouter()
    routes.include_router(router)
    routes.include_router(stage_routes.router)
    routes.include_router(regs.router)
    return routes


class Message(BaseModel):
    text: str
    id: str = ""
    to: str = ""


class Turn(BaseModel):
    sid: str
    kind: str = "chat"
    message_id: str = Field(
        default_factory=lambda: secrets.token_hex(12), min_length=1, max_length=80
    )
    msgs: list[Message] = []
    name: str = ""
    to: str | None = ""
    alive: list[str] = []
    cands: list[dict] = []
    prev: list[str] = []
    gift: str = ""
    stage_step: dict = {}
    search: bool = False


async def side_turn(current, req):
    s = current.session
    if req.kind == "npc":
        actors = [
            a
            for a in req.alive
            if a in s.script.actors
            and s.script.actors[a].private
            and not timing.closed(s, a)
            and a not in current.exited
        ]
        if not actors:
            return dict(ok=True, lines=[])
        actor = actors[len(s.dialogue) % len(actors)]
        result = await dialogue.speak(
            current, actor, "public", task="在公屏接一句刚才的话。", name=req.name
        )
        return dict(
            ok=True,
            lines=[dict(name=actor, text=result["line"])] if result["line"] else [],
            silent=result.get("silent", False),
        )
    actor = "群众" if req.kind == "crowd" else "寞寞"
    task = (
        "作为路人，顺着公屏聊一句。"
        if req.kind == "crowd"
        else "挑一件对方之前提到的事，问问后来怎么样了。"
    )
    result = await dialogue.speak(current, actor, "public", task=task, name=req.name)
    return dict(
        ok=bool(result["line"]),
        line=result["line"],
        lines=[result["line"]] if result["line"] else [],
    )


@router.post("/api/mogents/turn")
async def turn(req: Turn):
    text = req.msgs[-1].text if req.msgs else req.stage_step.get("text", "")
    if req.kind == "memecheck":
        try:
            verdict = await dialogue.ask(
                (dialogue.DATA / "memecheck.md").read_text(),
                dict(text=text, candidates=req.cands, previous=req.prev),
                timeout=4.5,
            )
            found = verdict.get("id") in [x.get("id") for x in req.cands]
            return dict(
                ok=True,
                meme=found and verdict.get("meme") is True,
                id=verdict.get("id", ""),
                conf=float(verdict.get("conf", 0)),
            )
        except Exception as exc:
            dialogue.log.warning("memecheck failed error=%s", type(exc).__name__)
            return dict(ok=False, meme=False, conf=0)
    async with stage_routes.locked(req.sid) as current:
        if req.kind in ("crowd", "npc", "callback"):
            return await side_turn(current, req)
        target = req.to if req.to in script().actors and req.to != "寞寞" else ""
        if current.session.state.node in ("stay1", "stay2", "stay3"):
            target = ""
        step = Step(
            sid=req.sid,
            text=text,
            player_name=req.name,
            message_id=req.message_id,
        )
        task = "对方想要一份小礼物，你准备递给他。" if req.kind == "gift" else ""
        result = await play(current, step, target=target, task=task)
        meme = result["decision"] == "meme"
        pending = ""
        if (
            req.search
            and not meme
            and req.kind == "chat"
            and not target
            and result["decision"] == "chat"
        ):
            known = storage.memes.find(text)
            if (
                known
                and not known[1].get("hidden")
                and storage.memes.norm(text) == known[0]
            ):
                meme = True
                storage.memes.hit(known[0])
            elif text.endswith("是什么梗") and storage.memes.learnable(
                text[:-4], req.name
            ):
                pending = storage.memes.start_deep(
                    req.sid, text, text[:-4], "", True, req.name
                )
        beat = dict(
            reply=result["reply"], react=result.get("react", "none"), viewers=[]
        )
        if req.kind == "gift" and req.gift in dialogue.GIFTS:
            beat["gift"] = dict(type=req.gift, params={})
        at = (
            dict(name=target, text=result["reply"][0])
            if target and result["reply"]
            else None
        )
        storage.record(
            req.sid,
            "turn",
            decision=result["decision"],
            silent=result.get("silent", False),
        )
        return dict(
            ok=True,
            beat=beat,
            at=at,
            stage_outcome=result,
            intent=result["decision"],
            safety=result.get("safety", False),
            meme=meme,
            meme_conf=1 if meme else 0,
            meme_span=text if meme else "",
            meme_pending=pending,
            silent=result.get("silent", False),
        )
