import asyncio
import secrets
import time

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import stage_routes, storage
from .monet_contract import rooms, script

router = APIRouter()


async def reap_sessions():
    while True:
        await asyncio.sleep(300)
        for sid, current in list(rooms.items()):
            if not current.lock.locked() and time.monotonic() - current.seen > 6 * 3600:
                del rooms[sid]


class SessionRequest(BaseModel):
    sid: str = Field(default_factory=lambda: secrets.token_urlsafe(12), pattern=r"^[A-Za-z0-9_-]{8,48}$")


@router.post('/api/session')
async def new_session(request: SessionRequest | None = None):
    sid = (request or SessionRequest()).sid
    async with stage_routes.locked(sid) as current:
        return dict(sid=sid, stage=current.view())


class NameRequest(BaseModel):
    name: str
    sid: str = ''


@router.post('/api/name')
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
    return routes
