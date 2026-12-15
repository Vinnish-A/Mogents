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

from monet import Session, Store, context, load, ring, validate_line
from scripts.momo import rules
from scripts.momo.rules import world

__all__ = [
    "Session",
    "Store",
    "context",
    "ring",
    "rules",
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
        self.last_react = "none"
        self.replies = {}
        self.recent = deque()
        self.cues = {}
        self.landed = None
        self.comforted27 = False
        self.game_receipts = {}
        self.results = []
        self.signals = {}
        self.called = []
        self.probe = ""
        self.tainted = self.store.meta.with_name("asked-room").exists()
        self.reset_clock()

    def reset_clock(self):
        self.drag_started = None
        self.since = time.monotonic()
        self.ticket = secrets.token_hex(12)

    @property
    def store(self):
        return Store(Path(os.environ["MOMO_STATE"]) / "story", self.sid)

    @property
    def exited(self):
        return rules.exited(self.session)

    def advance(self):
        if self.landed is not None:
            rules.advance_visits(self.session, int(time.time() - self.landed))

    def view(self):
        stage = self.session.stage()
        if stage["node"] in ("stay1", "stay2", "stay3", "automatic"):
            count = ("stay1", "stay2", "stay3", "automatic").index(stage["node"])
            stage["tablemate_evasion_count"] = count
            beat = self.session.script.beats[f"stay{min(count + 1, 3)}"]
            stage["gray"] = next(
                x.text for x in beat.examples if x.channel == "composer"
            )
            if count:
                stage["motion"] = dict(name="tablemate_evasion_3tier", tier=count)
        node = stage["node"]
        tables = self.session.script.tables
        if node in tables["scene_notes"]:
            stage["scene_note"] = tables["scene_notes"][node]
        if stage["act"] in ("II", "III", "IV"):
            stage["replay_durations"] = rules.replay_catalog(self.session)
        if node in ("called", "ready"):
            stage["hesitation"] = rules.hesitation(self.session, self.called)
        if node in tables["erase"]:
            stage["draft"] = tables["erase"][node]
        if node == "anonymous":
            answer = next(
                x.text
                for x in self.session.script.beats[node].examples
                if x.intent == "forgive"
            )
            stage["post"] = [tables["posts"]["forgive"], answer]
        if node == "shadow":
            stage["clip"] = tables["vod"]["868:end"]
        if node == "screenshot":
            stage["clip"] = tables["moments"][node]
        if node == "laugh":
            stage["motion"] = {"name": "nailoong_belly_laugh"}
        stage.pop("events")
        stage["ticket"] = self.ticket
        stage["remaining"] = (
            max(0, stage["timeout"] - (time.monotonic() - self.since))
            if stage["timeout"]
            else None
        )
        if stage["node"] == "rooster":
            stage["not_before"] = max(
                0, 180 - (time.time_ns() - self.store.started) / 1e9
            )
        w = self.session.state
        stage["qbox_closed"] = w.values.get("box") == "locked"
        stage["qbox_quota"] = w.values.get("quota", 0)
        stage["comforted27"] = self.comforted27
        stage["unlocked"] = [
            d
            for d, k in (
                ("d0412", "v412"),
                ("d0655", "v655"),
                ("d0868", "v868"),
                ("d0001", "day0"),
            )
            if w.values.get(k)
        ]
        stage["exited"] = self.exited
        if self.landed is not None:
            stage["found"] = [
                actor for actor in stage["exited"] if w.counts.get("found_" + actor)
            ]
        if self.drag_started is not None:
            stage["remaining"] = None
        stage["departures"] = (
            rules.departures(self.session, self.called) if self.called else []
        )
        stage["departure_delays"] = {
            actor: rules.wait_seconds(self.session, actor, bool(self.exited) or i > 0)
            for i, actor in enumerate(stage["departures"])
        }
        stage["bound"] = sorted(w.bound)
        if stage["act"] in ("IV", "V"):
            stage["saved"] = bool(w.values.get("saved"))
        stage["revision"] = len(self.session.records)
        return stage

    def apply(self, command):
        previous = self.session.state.node
        self.session.apply(command)
        if self.session.state.node == "landing" and previous != "landing":
            self.landed = time.time()
        if previous == "called" and self.session.state.node == "ready":
            self.ticket = secrets.token_hex(12)
        else:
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
                landed=self.landed,
                elapsed=time.monotonic() - self.since,
                signals=self.signals,
                comforted27=self.comforted27,
                results=self.results,
                called=self.called,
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
        self.comforted27 = meta["comforted27"]
        self.results = meta["results"]
        self.game_receipts.clear()
        self.signals = meta["signals"]
        self.called = meta["called"]
        self.memory, self.probe, self.landed = (
            meta["memory"],
            meta["probe"],
            meta["landed"],
        )
        self.last_react = "none"
        self.cues.clear()
        self.replies.clear()
        self.reset_clock()
        self.since -= meta["elapsed"]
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
