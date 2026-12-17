"""Ending C belongs to the script. A browser notification cannot award it."""

import os
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import critical, dialogue
from .stage_routes import locked

router = APIRouter(prefix="/api/regs")


class Request(BaseModel):
    sid: str
    pid: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,40}$")
    alive: list[str] = []
    card: dict = {}
    ending: str = ""
    why: str = "tick"


def marker(pid):
    return Path(os.environ["MOMO_STATE"]) / "regs" / (pid + ".c")


def forget(pid):
    marker(pid).unlink(missing_ok=True)


@router.post("/tick")
async def tick(req: Request):
    async with locked(req.sid) as current:
        rows = req.card.get("lines", [])
        current.feed = dialogue.heard(rows)
        lines = []
        if not req.card.get("quiet"):
            alive = [a for a in critical.present(current) if a in req.alive]
            said = await dialogue.volunteer(current, alive, rows, asked=req.why == "ask")
            if said:
                lines.append(said)
        return dict(ok=True, lines=lines)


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
