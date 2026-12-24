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
from random import Random

from monet import Session, Store, check, context, jump, load, ring, validate_line
from scripts.momo import knowledge, rules, timing
from scripts.momo.rules import world

__all__ = [
    "Session",
    "Store",
    "context",
    "ring",
    "knowledge",
    "rules",
    "timing",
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


@cache
def jump_graph():
    story = script()
    paths = check(story)["witnesses"]
    # A death after the call shows the frozen list and unfulfilled pacts.
    paths["dead"] = paths["ready"] + [
        dict(op="timeout", elapsed=story.beats["ready"].timeout.seconds)
    ]
    # The checker folds the score adjustments into one automatic transition.
    path = paths["clear"][:-1] + [
        dict(op="choice", name="early_夜航"),
        dict(op="report", event=dict(type="premature", source="session",
             message_id="early", origin="session", confidence=1)),
    ]
    return dict(witnesses={**paths, **dict.fromkeys(
        ["loss0", "loss1", "loss2", "loss3", "after_loss"], path
    )})


BUILDING = {"gate", "hall", "mislead", "stairs", "room314", "trap",
            "ritual", "slip1", "slip2", "unplug", "light", "Ω"}


# 已经把 868 的真相跟 27 说过了
TOLD_27 = ("last_27", "last_vague_27", "habit_27", "habit_vague_27", "xiaolin_27")


class Room:
    def __init__(self, sid):
        self.lock = asyncio.Lock()
        self.seen = time.monotonic()
        self.sid = sid
        self.session = Session(script(), seed=secrets.randbits(63))
        self.memory = {}
        self.draft = None  # this turn's merged answer, see dialogue.understand
        self.last_react = "none"
        self.replies = {}
        self.recent = deque()
        self.feed = []  # the public feed as the page last showed it, see dialogue.heard
        self.dates = {}  # day number -> date, as the page's calendar shows it
        self.hour = None  # the player's local hour; the room runs on the player's clock
        self.dark = None  # whether the page lights the room for night
        self.cues = {}
        self.landed = None
        self.comforted27 = False
        self.game_receipts = {}
        self.results = []
        self.pending = {}
        self.answered = {}
        self.early_questions = {}
        self.followups = []
        self.asked = set()  # 30 秒从她要完笔、或者「救我」落到她身上的那一刻起算，各算一次
        self.pending_speech=[]
        self.reaction=None
        self.last_words={}

        self.proposed_words = {}
        self.signals = {}
        self.called = []
        self.stall_at = self.progress_key = None
        self.playing_game = False
        self.jump_grace = False  # 断点直接跳进第四幕 empty 以后的节点时，补上 empty 那 2 分钟宽限
        self.left_at = None
        self.greeted = ""  # 芝士还没问，他先说了是考研、期末还是来看看
        self.probe = ""
        self.tainted = self.store.meta.with_name("asked-room").exists()
        self.reset_clock()

    def jump(self, node, report):
        from .turns import stage_lines

        fresh = Room(self.sid)
        def record(session, command):
            fresh.session = session
            if command["op"] in ("action_settled", "choice", "timeout"):
                stage_lines(fresh, record=True)

        session = jump(script(), report, node, seed=self.session.seed, before=record)
        fresh.session = session
        w = session.state
        fresh.signals = dict.fromkeys(w.bound, "救我")
        if "called" in w.visited or "ready" in w.visited:
            fresh.called = sorted(w.bound)
        if "landing" in w.visited:
            fresh.landed = time.time()
        # Use the entrance clock, not a pause inside the new performance.
        seconds = 0
        for beat, at in (("rooster", 180), ("request", 360), ("visitor", 480),
                         ("archive", 660), ("pardon", 900), ("tapping", 1080),
                         ("empty", 1260), ("negotiate", 1500), ("clear", 2100)):
            if beat in w.visited:
                seconds = at
        if "shortcut" in w.visited or "light" in w.visited:
            seconds = 1200
        fresh.store.write(fresh.store.meta, {"started": time.time_ns() - seconds * 10**9})
        fresh.lock = self.lock
        fresh.reset_clock()
        fresh.jump_grace = session.script.beats[w.node].act == "IV"
        self.__dict__.update(vars(fresh))

    def rewind(self, at):
        """Return to a checkpoint of this run; the entrance clock keeps running."""
        session = self.session.restore_checkpoint(at)
        fresh = Room(self.sid)
        fresh.session = session
        w = session.state
        fresh.signals = {a: s for a, s in self.signals.items() if a in w.bound}
        if "called" in w.visited or "ready" in w.visited:
            fresh.called = [a for a in self.called if a in w.bound]
        if "landing" in w.visited:
            fresh.landed = time.time()
        fresh.lock = self.lock
        self.__dict__.update(vars(fresh))

    def screen_name(self, actor, node, at):
        if actor == "死号借用":
            return self.session.script.tables["borrowed"][node]
        if actor == "群众":
            return f"游客_{Random(f'{self.session.seed}/{at}').randrange(1000, 10000)}"
        return actor

    def visible_dialogue(self):
        session = self.session
        node = session.script.entry
        checkpoints = iter(session.checkpoints)
        point = next(checkpoints, None)
        for item in session.dialogue:
            line = item["line"]
            channel = line["channel"]
            if channel not in ("public", "tablemate", "qbox") and not channel.startswith("dm:"):
                continue
            while point and point["at"] < item["at"]:
                node = point["node"]
                point = next(checkpoints, None)
            if channel == "public" and line.get("actor"):
                line = dict(line, actor=self.screen_name(line["actor"], node, item["at"]))
            yield line

    def scene(self):
        session = self.session
        w = session.state
        flags = w.values
        node = w.node
        act = session.stage()["act"]
        people = {a: flags["state" + a] for a in rules.RESIDENTS}
        if node == "taken":
            people["芝士焗饭"] = "dead"
        if flags["split"] and people["27"] == "open":
            people["27"] = "blocked"
        pocket = node in {"pen_wait", "catch_pen", "blackout", "window",
                          "pen", "lit", "called", "ready", "good"}
        camera = ("building" if node in BUILDING else
                  "tablemate" if act == "V" and node != "clear" else
                  "empty" if node in ("empty", "back") else "desk")
        return dict(
            elapsed=int(self.elapsed()), seed=session.seed & 0xffffffff,
            residents=people, saved=bool(flags["saved"]), camera=camera,
            checkpoint=node if node in BUILDING else None,
            mic="request" in w.visited, caught="catch_pen" in w.visited,
            pen="player" if pocket else "desk", spent=bool(flags["spent"]),
            dialogue=list(self.visible_dialogue())[-150:],
        )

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

    def elapsed(self):
        return max(0, (time.time_ns() - self.store.started) / 1e9)

    def reconcile(self):
        from .deferred import resolve

        # Reporting the shadow is the first half of the 868 ending proof.
        # Monet caps the two halves together at the original 20 points.
        s = self.session
        if s.state.values["saw_shadow"] and any(
            e["type"] == "last_vague_27" for e in s.stage()["events"]
        ):
            s.report(
                dict(
                    type="last_vague_27",
                    source="dm:27",
                    message_id="shadow",
                    origin="prior/shadow",
                    confidence=1,
                )
            )
        resolve(self)

    def fourth_clock(self):
        s = self.session
        if s.script.beats[s.state.node].act != "IV":
            return
        key = timing.progress(s), dict(self.signals)
        deadline = timing.stall_deadline(
            self.stall_at, self.elapsed(),
            grace=s.state.node == "empty" or self.jump_grace,
            progressed=self.progress_key is not None and key != self.progress_key,
            playing=self.playing_game,
        )
        # Keep the existing deadline for saves. An in-flight browser game isn't restored.
        if deadline is not None:
            self.stall_at = deadline
        self.progress_key = key
        return deadline

    def advance(self):
        s = self.session
        old = (s.state.node, s.state.active)
        stall = self.fourth_clock()
        if timing.deadline(s, stall) is not None:
            timing.tick(s, self.elapsed(), stall)
        if old != (s.state.node, s.state.active):
            self.reset_clock()
            self.reconcile()
        if self.landed is not None:
            rules.advance_visits(self.session, int(time.time() - self.landed))

    def outcome(self):
        result = rules.outcome(self.session, self.called)
        for actor, item in result["broken"].items():
            if self.last_words.get(actor):
                item["message"] = self.last_words[actor]
        if self.session.state.node == "C":
            result["survived"] = {
                actor: self.last_words.get(actor)
                for actor in self.exited
                if actor not in result["dead"]
            }
        return result

    async def finish_messages(self):
        from .deferred import flush

        await flush(self)
        if self.session.state.node == "dead":
            await self.farewells()

    async def aftermath(self):
        """The broadcast is over. Whoever is still alive says one last thing in private."""
        if self.session.state.node != "C":
            return
        from .dialogue import speak

        dead = self.outcome()["dead"]

        async def relief(actor):
            if actor in self.last_words:
                return
            out = await speak(
                self,
                actor,
                "dm:" + actor,
                intent="survived",
                decision="survived",
                message="",
                record=False,
                task=self.session.script.tables["survived"]["all"]
                + self.session.script.tables["survived"].get(actor, ""),
            )
            self.last_words[actor] = out["line"]

        await asyncio.gather(
            self.farewells(), *(relief(a) for a in self.exited if a not in dead)
        )

    async def farewells(self):
        from .dialogue import speak

        async def farewell(actor):
            if actor in self.last_words:
                return
            point = self.session.script.tables["broken_messages"][actor]
            status = (
                "你答应过一看到口令就退网，可他一直没在公屏喊，所以你没退。不能说他喊过，也别让他再喊。"
                if actor not in self.called
                else "他在公屏喊了口令，你看见了，但临到头没敢退。"
            )
            out = await speak(
                self,
                actor,
                "dm:" + actor,
                decision="death",
                message="",
                record=False,
                task=status + "你当时的心思：" + point + "。现在用一句话告诉他你为什么没退，别只发标点，说完就不再吭声。"
            )
            self.last_words[actor] = out["line"]

        await asyncio.gather(
            *(farewell(a) for a in self.outcome()["broken"])
        )

    def gray(self, intent):
        return next(
            x.text
            for x in self.session.script.beats["negotiate"].examples
            if x.channel == "composer" and x.intent == intent
        )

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
        if stage["act"] == "IV":
            w = self.session.state
            told = any(w.counts.get(k) for k in TOLD_27)
            shield = w.values["v868"] and w.values["state27"] == "open" and not told
            # 网页是叠着更新的，收起时也要明说
            stage["warn27"] = self.gray("warn27") if shield else ""
            stage["wavering"] = rules.wavering(self.session)
        tables = self.session.script.tables
        if node in BUILDING:
            stage["reverse_sense"] = "mislead" in self.session.state.visited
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
        if node == "memory":
            stage["named"] = rules.pen_named(self.session)
        if node == "shadow":
            stage["clip"] = tables["vod"]["868:end"]
        if node == "screenshot":
            stage["clip"] = tables["moments"][node]
        if node == "laugh":
            stage["motion"] = {"name": "nailoong_belly_laugh"}
        if stage["active"] and stage["active"][0] == "insert":
            name = stage["active"][1]
            if (
                name in ("walkout", "realize")
                and not self.session.state.values["split"]
            ):
                stage["interruption"] = dict(
                    channel="dm:27", speaker="27", text=tables["interruptions"][name]
                )
            if (
                name == "premature"
                and self.session.state.values["saved"]
                and self.session.state.values["state芝士焗饭"] == "dead"
            ):
                stage["interruption"] = dict(
                    channel="public",
                    speaker="芝士焗饭",
                    text=tables["interruptions"][name],
                )
        stage.pop("events")
        stage["ticket"] = self.ticket
        stage["live_reaction"]=bool(self.reaction and self.reaction[0]==node)
        stage["remaining"] = (
            max(0, stage["timeout"] - (time.monotonic() - self.since))
            if stage["timeout"] and node not in timing.GREETING  # 这几级由页面停表，到点只听它报
            else None
        )
        stall = self.fourth_clock()
        if stage["act"] == "IV":
            stage["stall_in"] = None if stall is None else max(0, stall - self.elapsed())
            stage["choices"] = [k for k in stage["choices"] if k != "stall"]
        deadline = timing.deadline(self.session, stall)
        if deadline is not None:
            elapsed = self.elapsed()
            remaining = max(0, deadline - elapsed)
            if node == "shadow_reply":
                remaining = min(remaining, stage["remaining"])
            stage["timeout"] = max(1, int(remaining + 0.999))
            stage["remaining"] = remaining
        if self.followups:
            stage["followups"] = self.followups.copy()
        if stage["node"] == "rooster":
            stage["not_before"] = max(
                0, 180 - (time.time_ns() - self.store.started) / 1e9
            )
        w = self.session.state
        stage["qbox_closed"] = w.values.get("box") == "locked"
        stage["qbox_quota"] = w.values.get("quota", 0)
        stage["qbox_reveal"] = rules.qbox_reveal(self.session)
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
        if node == "dead":
            stage["death"] = self.outcome()
        stage["revision"] = len(self.session.records)
        stage["advances"] = sum(timing.advanced(r["command"]) for r in self.session.records)
        return stage

    def catch_up(self):
        """Count only real time spent away, retaining the remainder of a round."""
        s = self.session
        now = time.monotonic()
        while not s.state.away and not s.state.active and self.drag_started is None:
            node = s.state.node
            if timing.deadline(s) is not None and node != "shadow_reply":
                break
            duration = s.stage()["timeout"]
            if not duration or now - self.since < duration:
                break
            s.apply(dict(op="timeout", elapsed=duration))
            self.since += duration
            if not node.startswith("stay"):
                break

    def apply(self, command):
        active = self.session.state.active
        ticket = self.ticket
        previous = self.session.state.node
        self.followups.clear()
        self.session.apply(command)
        if self.greeted and self.session.state.node == "welcome":
            # 他早说过了，芝士不再问一遍
            self.session.apply(dict(op="choice", name=self.greeted))
            self.greeted = ""
            self.reaction = (self.session.state.node, [])
        if command["op"] == "leave":
            self.playing_game = False
            self.left_at = time.monotonic()
        elif command["op"] == "return":
            self.left_at = None
            if previous == self.session.state.node:
                self.catch_up()
        self.reconcile()
        self.advance()
        if command["op"] == "return" and self.session.state.node.startswith("stay"):
            self.ticket = secrets.token_hex(12)
            return self.view()
        if self.session.state.node == "landing" and previous != "landing":
            self.landed = time.time()
        if previous == self.session.state.node:
            self.ticket = secrets.token_hex(12)
        elif (previous, self.session.state.node) in {
            ("called", "ready"),
            ("ritual", "slip1"),
            ("slip1", "slip2"),
        }:
            self.drag_started = None
            self.ticket = secrets.token_hex(12)
        else:
            self.reset_clock()
        # A timed transition can carry a playing insert into the next beat.
        # Its original receipt must still finish that same performance.
        if (
            command["op"] in ("timeout", "choice")
            and active
            and active[0] == "insert"
            and active == self.session.state.active
        ):
            self.ticket = ticket
        return self.view()

    def report(self, event, line):
        before = self.session.stage()
        self.session.report(event, line)
        if event and event["type"] in ("game_start", "game_end", "dark_done", "dark_lost"):
            self.playing_game = event["type"] == "game_start"
        self.reconcile()
        after = self.session.stage()
        if before["node"] != after["node"]:
            self.reset_clock()
        elif before["active"] != after["active"]:
            self.ticket = secrets.token_hex(12)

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
                stall_at=self.stall_at,
                elapsed=time.monotonic() - self.since,
                away_elapsed=time.monotonic() - self.left_at
                if self.left_at is not None
                else None,
                pending=list(self.pending.values()),
                answered=self.answered,
                early_questions=self.early_questions,
                greeted=self.greeted,
                signals=self.signals,
                proposed_words=self.proposed_words,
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
        self.playing_game = False
        self.stall_at = meta.get("stall_at")
        self.progress_key = None
        self.comforted27 = meta["comforted27"]
        self.results = meta["results"]
        self.game_receipts.clear()
        from .deferred import keep

        self.pending.clear()
        self.followups.clear()
        self.pending_speech.clear()
        self.last_words.clear()
        self.reaction=None
        self.answered = meta["answered"]
        self.early_questions = meta["early_questions"]
        self.greeted = meta.get("greeted", "")
        for item in meta["pending"]:
            keep(self, **item)
        self.proposed_words = meta.get("proposed_words", {})
        self.signals = meta["signals"]
        self.called = meta["called"]
        self.memory, self.probe, self.landed = (
            meta["memory"],
            meta["probe"],
            meta["landed"],
        )
        self.last_react = "none"
        self.cues.clear()
        self.feed.clear()
        self.draft = None
        self.replies.clear()
        self.reset_clock()
        self.since -= meta["elapsed"]
        self.left_at = (
            time.monotonic() - meta["away_elapsed"]
            if meta["away_elapsed"] is not None
            else None
        )
        self.advance()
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
