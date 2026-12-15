import asyncio
import time
from contextlib import asynccontextmanager

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import dialogue
from .monet_contract import forget, ring, room, rooms, script
from .nickname import NicknameGatekeeper, NicknameSessionState

router = APIRouter(prefix="/api/mogents")


@asynccontextmanager
async def locked(sid):
    try:
        current = room(sid)
        async with current.lock:
            if rooms.get(sid) is not current:
                raise ValueError("expired")
            yield current
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(400, "无效的会话、操作或存档") from exc


async def review_nickname(name, *, sid=""):
    gate = NicknameGatekeeper(llm=dialogue.client())
    if not sid:
        return (await asyncio.to_thread(gate.review, name)).public_payload()
    async with locked(sid) as current:
        if not hasattr(current, "names"):
            current.names = NicknameSessionState()
        return (await asyncio.to_thread(gate.review, name, current.names)).public_payload()


@router.get("/health")
def health():
    return dict(ok=True, nodes=len(script().beats), entry=script().entry, active_sessions=len(rooms))


@router.get("/story/{sid}")
async def story(sid: str):
    async with locked(sid) as current:
        return current.view()


@router.get("/story/{sid}/ring")
async def graph(sid: str):
    async with locked(sid) as current:
        return ring(current.session)


@router.post("/story/{sid}/choose/{choice}")
async def choose(sid: str, choice: str):
    async with locked(sid) as current:
        return current.apply(dict(op="choice", name=choice))


@router.post("/story/{sid}/save/{slot}")
async def save(sid: str, slot: int):
    async with locked(sid) as current:
        return current.save(slot)


@router.post("/story/{sid}/restore/{slot}")
async def restore(sid: str, slot: int):
    async with locked(sid) as current:
        return current.restore(slot)


class Receipt(BaseModel):
    ticket: str
    name: str


@router.post("/story/{sid}/settle")
async def settle(sid: str, receipt: Receipt):
    async with locked(sid) as current:
        active = current.session.stage()["active"]
        if not active or receipt.ticket != current.ticket or active[1] != receipt.name:
            raise HTTPException(409, "演出回执已过期")
        op = "action_settled" if active[0] == "action" else "finish"
        return current.apply(dict(op=op, name=receipt.name))


@router.post("/story/{sid}/{op}")
async def timer(sid: str, op: str):
    async with locked(sid) as current:
        if op == "leave":
            return current.apply(dict(op=op))
        if op in ("timeout", "return"):
            return current.apply(dict(op=op, elapsed=int(time.monotonic() - current.since)))
        raise HTTPException(400)


class SessionRequest(BaseModel):
    sid: str


@router.post("/forget")
async def clear(req: SessionRequest):
    try:
        return dict(ok=True, removed=await forget(req.sid))
    except ValueError as exc:
        raise HTTPException(400) from exc
