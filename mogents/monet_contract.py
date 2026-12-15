"""One server-owned Monet session per browser session."""
import asyncio
import os
import re
import secrets
import shutil
import time
from functools import cache
from pathlib import Path

from monet import Session, Store, context, load, ring, settlement, validate_line

ROOT = Path(__file__).resolve().parents[2] / "Monet"
SCRIPT = Path(os.getenv("MOMO_SCRIPT", ROOT / "scripts/momo"))


@cache
def script():
    return load(SCRIPT)


class Room:
    def __init__(self, sid):
        self.lock = asyncio.Lock()
        self.seen = time.monotonic()
        self.sid = sid
        self.session = Session(script(), seed=secrets.randbits(63))
        self.memory = {}
        self.reset_clock()

    def reset_clock(self):
        self.since = time.monotonic()
        self.ticket = secrets.token_hex(12)

    @property
    def store(self):
        return Store(Path(os.environ["MOMO_STATE"]) / "story", self.sid)

    def view(self):
        stage = self.session.stage()
        stage.pop("events")
        if stage["active"]:
            stage["ticket"] = self.ticket
        return stage

    def apply(self, command):
        self.session.apply(command)
        self.reset_clock()
        return self.view()

    def report(self, event, line):
        before = self.session.stage()
        self.session.report(event, line)
        after = self.session.stage()
        if any(before[k] != after[k] for k in ("node", "active", "away")):
            self.reset_clock()

    def save(self, slot):
        self.store.save(slot, self.session)
        return dict(self.view(), slot=slot)

    def restore(self, slot):
        self.session = self.store.load(slot, script())
        self.memory.clear()
        self.reset_clock()
        return self.view()


rooms = {}


def room(sid):
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", sid):
        raise ValueError("invalid session")
    if sid not in rooms:
        rooms[sid] = Room(sid)
    current = rooms[sid]
    current.seen = time.monotonic()
    return current


async def forget(sid):
    current = room(sid)
    async with current.lock:
        rooms.pop(sid, None)
        shutil.rmtree(current.store.root)
    return True
