import asyncio
import secrets
import time

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import dialogue, regs, stage_routes, storage
from .jest import Seen
from .monet_contract import rooms, rules, script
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
    gift: str = ""
    stage_step: dict = {}
    heard_scream: bool = False
    search: bool = False
    recent: list[dict] = []
    dark: float | None = None
    dates: dict[str, str] = {}
    visitor: str = Field("", max_length=24)
    paper: tuple[int, int] = (3, 17)
    activity: str | None = None
    seen: Seen = Seen()


async def side_turn(current, req):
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
    async with stage_routes.locked(req.sid) as current:
        if req.recent:
            current.feed = dialogue.heard(req.recent)
        if req.dark is not None:
            current.dark = req.dark
        if req.kind in ("crowd", "callback"):
            current.activity = req.activity
            current.paper = req.paper
            return await side_turn(current, req)
        target = req.to if req.to in script().actors and req.to != "寞寞" else ""
        if current.session.state.node in ("stay1", "stay2", "stay3"):
            target = ""
        step = Step(
            sid=req.sid,
            text=text,
            dates=req.dates,
            visitor=req.visitor,
            paper=req.paper,
            activity=req.activity,
            player_name=req.name,
            message_id=req.message_id,
            seen=req.seen,
            heard_scream=req.heard_scream,
        )
        task = "对方想要一份小礼物，你准备递给他。" if req.kind == "gift" else ""
        result = await play(current, step, target=target, task=task)
        if (
            req.search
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
                storage.memes.hit(known[0])
            elif text.endswith("是什么梗") and storage.memes.learnable(
                text[:-4], req.name
            ):
                storage.memes.start_deep(
                    req.sid, text, text[:-4], "", True, req.name
                )
        reply, viewers = result["reply"], result.get("viewers", [])
        # A resident who was named answers under his own name; the host never types his line.
        if not target and result.get("speaker") in rules.RESIDENTS:
            viewers = [dict(name=result["speaker"], text=t) for t in reply] + viewers
            reply = []
        beat = dict(
            reply=reply,
            react=result.get("react", "none") if reply else "none",
            viewers=viewers,
        )
        if req.kind == "gift" and req.gift in dialogue.GIFTS:
            beat["gift"] = dict(type=req.gift, params={})
        at = (
            dict(name=target, text=result["reply"][0])
            if target and result["reply"] and result["speaker"] == target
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
            silent=result.get("silent", False),
        )
