"""One server-owned Monet session per browser session."""

import asyncio
import json
import os
import re
import secrets
import shutil
import time
from collections import deque
from functools import cache
from hashlib import sha256
from pathlib import Path

from monet import Session, Store, context, load, ring, settlement, validate_line

__all__ = [
    "Session",
    "Store",
    "context",
    "ring",
    "settlement",
    "validate_line",
    "script",
    "room",
    "Room",
    "world",
    "speaker",
    "display",
    "rooms",
    "forget",
]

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
        self.replies = {}
        self.recent = deque()
        self.cues = {}
        self.exited = []
        self.probe = ""
        self.tainted = self.store.meta.with_name("asked-room").exists()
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
        previous = self.session.state.node
        self.session.apply(command)
        if not (previous == "called" and self.session.state.node == "ready"):
            self.reset_clock()
        return self.view()

    def report(self, event, line):
        before = self.session.stage()
        self.session.report(event, line)
        after = self.session.stage()
        if any(before[k] != after[k] for k in ("node", "active", "away")):
            self.reset_clock()

    def save(self, slot):
        store = self.store
        store.save(slot, self.session)
        store.write(
            store.root / f"memory-{slot}.json",
            dict(
                memory=self.memory,
                probe=self.probe,
                digest=sha256(store.slot(slot).read_bytes()).hexdigest(),
                exited=self.exited,
            ),
        )
        return dict(self.view(), slot=slot)

    def restore(self, slot):
        store = self.store
        session = store.load(slot, script())
        meta = json.loads((store.root / f"memory-{slot}.json").read_text())
        if sha256(store.slot(slot).read_bytes()).hexdigest() != meta["digest"]:
            raise ValueError("memory mismatch")
        self.session = session
        self.memory, self.probe, self.exited = (
            meta["memory"],
            meta["probe"],
            meta["exited"],
        )
        self.cues.clear()
        self.replies.clear()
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


def world(seed):
    """Same Mulberry32 draws and Fisher-Yates order as site/js/vod.js."""
    t = seed & 0xFFFFFFFF or 20261213

    def draw(size):
        nonlocal t
        t = (t + 0x6D2B79F5) & 0xFFFFFFFF
        r = ((t ^ (t >> 15)) * (1 | t)) & 0xFFFFFFFF
        r ^= (r + (r ^ (r >> 7)) * (61 | r)) & 0xFFFFFFFF
        return ((r ^ (r >> 14)) * size) >> 32

    door = (3 + draw(4)) * 100 + 3 + draw(12)
    ranks = list(range(1, 10))
    for i in range(8, 0, -1):
        j = draw(i + 1)
        ranks[i], ranks[j] = ranks[j], ranks[i]
    return "".join(map(str, ranks[:4])), f"{311 if door == 314 else door:04}"


def speaker(session, channel, target=""):
    actors = session.script.actors
    if channel.startswith("dm:"):
        target = channel[3:]
        if target not in actors or actors[target].private != channel:
            raise ValueError("unknown private channel")
    if target and target in actors and channel in actors[target].channels:
        return target
    return next(
        (key for key, actor in actors.items() if channel in actor.channels), None
    )


def display(session, ctx, text, index=None, facts=None):
    line = dict(
        channel=ctx["channel"], actor=ctx["actor"], text=text, facts=facts or []
    )
    command = None
    if index is not None:
        example = ctx["examples"][index]
        validate_line(ctx, index, text, line["facts"])
        line["example"] = index
        if example["qa"]:
            beat = session.script.beats[ctx["node"]]
            original = next(
                i
                for i, x in enumerate(beat.examples)
                if x.model_dump(exclude={"when"}) == example
            )
            command = dict(op="display", index=original)
    session.apply(command, line)
