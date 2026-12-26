"""Ending C belongs to the script. A browser notification cannot award it."""

import os
from copy import copy, deepcopy
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import critical, dialogue
from .monet_contract import timing
from .stage_routes import locked

router = APIRouter(prefix="/api/regs")


class Request(BaseModel):
    sid: str
    pid: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,40}$")
    alive: list[str] = []
    card: dict = {}
    ending: str = ""
    ticket: str = ""


def marker(pid):
    return Path(os.environ["MOMO_STATE"]) / "regs" / (pid + ".c")


def forget(pid):
    marker(pid).unlink(missing_ok=True)


@router.post("/tick")
async def tick(req: Request):
    async with locked(req.sid) as current:
        if req.card.get("quiet") or (req.ticket and req.ticket != current.ticket):
            return dict(ok=True, lines=[])
        alive = [a for a in critical.present(current) if a in req.alive]
        if current.session.state.node not in timing.ABSENT:
            alive.append("寞寞")
        # 挑人、打字都在锁外。只有真正上屏的消息才会随下一轮的公屏记录传回来。
        ticket = current.ticket
        snapshot = copy(current)
        script = current.session.script
        snapshot.session = deepcopy(current.session, {id(script): script})
        snapshot.activity = req.card.get("activity")
        snapshot.steam = req.card.get("steam") is True
        snapshot.public_moves = [a for a in req.card.get("completed", []) if a in dialogue.PUBLIC_MOVES]
    said = await dialogue.volunteer(snapshot, alive, req.card.get("lines", []))
    if not said or current.ticket != ticket or current.held_at is not None:
        return dict(ok=True, lines=[])
    if said["name"] != "寞寞" and said["name"] not in critical.present(current):
        return dict(ok=True, lines=[])
    return dict(ok=True, lines=[said])


@router.post("/attempt")
async def attempt(req: Request):
    async with locked(req.sid) as current:
        stage = current.view()
        return dict(
            ok=True, verdict="c" if stage["ending"] and stage["node"] == "C" else "no"
        )


@router.post("/ended")
async def ended(req: Request):
    async with locked(req.sid) as current:
        stage = current.view()
        if not (req.ending == "C" and stage["ending"] and stage["node"] == "C"):
            return dict(ok=False, why="unconfirmed")
        path = marker(req.pid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return dict(ok=True)
