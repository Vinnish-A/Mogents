"""One server-owned Monet session per browser session."""

import asyncio
import json
import os
import pickle
import re
import secrets
import shutil
import time
from collections import deque
from functools import cache
from hashlib import sha256
from pathlib import Path
from random import Random

from monet import Session, Store, replay, check, context, jump, load, validate_line
from monet.schema import unique
from scripts.momo import knowledge, migrate, rules, timing
from scripts.momo.rules import world

__all__ = [
    "Session",
    "Store",
    "context",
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


def witnesses():
    """走一遍整张剧情图要四十多秒：按剧本和代码的内容存一份，剧本没改就直接用。"""
    code = sorted([*ROOT.glob("monet/*.py"), *SCRIPT.rglob("*.py"), *SCRIPT.rglob("*.json")])
    key = sha256(b"".join(f.read_bytes() for f in code)).hexdigest()[:16]
    saved = Path.home() / ".cache/momo" / f"witnesses-{key}.pickle"
    if not saved.exists():
        saved.parent.mkdir(parents=True, exist_ok=True)
        fresh = saved.with_suffix(f".{os.getpid()}")
        fresh.write_bytes(pickle.dumps(check(script())["witnesses"]))
        fresh.replace(saved)
    return pickle.loads(saved.read_bytes())


@cache
def jump_graph():
    story = script()
    paths = witnesses()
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


BUILDING = {"gate", "hall", "stairs", "room314", "trap",
            "ritual", "slip1", "slip2", "unplug"}


# 已经把 868 的真相跟 27 说过了
TOLD_27 = ("last_27", "last_vague_27", "habit_27", "habit_vague_27", "xiaolin_27")


class Room:
    def __init__(self, sid):
        self.lock = asyncio.Lock()
        self.seen = time.monotonic()
        self.sid = sid
        self.session = Session(script(), seed=secrets.randbits(63))
        self.memory = {}
        self.jests = []  # what he has joked about or cursed on the feed tonight, and what she said back
        self.draft = None  # this turn's merged answer, see dialogue.understand
        self.last_react = "none"
        self.replies = {}
        self.recent = deque()
        self.view_now = None
        self.activities = deque(maxlen=5)
        self.public_moves = []
        self.steam = False
        self.feed = []  # the public feed as the page last showed it, see dialogue.heard
        self.activity = None
        self.paper = (3, 17)  # the set and question she is writing
        self.visitor = ""  # the newcomer who was thrown out in act II, as the page named them
        self.dates = {}  # day number -> date, as the page's calendar shows it
        self.dark = None  # how dark it is outside her window: 0 the opening afternoon, 1 night
        self.cues = {}
        self.landed = None
        self.comforted27 = False
        self.game_receipts = {}
        self.results = []
        self.pending = {}
        self.answered = {}
        self.early_questions = {}
        self.followups = []
        self.back_at = None  # 第四幕她坐回来的时刻
        self.chatted = {}  # 每个私聊里玩家最后一次说话是第几秒
        self.voided = set()  # 已经说过约定作废的人
        self.willing = {}  # 谁肯了，从第几秒起
        self.offered = set()  # 暗号是他自己定的，玩家还能换一个
        self.reached = set()  # 只来一次的话，说过的记在这里
        self.tried = {}  # 常驻自己拿主意做过的事，见 wish
        self.weighed, self.weighed_at, self.idled = {}, {}, {}  # 各人看到第几条、上次拿主意是第几秒
        self.posted = {}  # 常驻匿名投进提问箱的问题：她回答的那条记录 → 问题
        self.spoken_row, self.spoken_at, self.moved_at, self.stirring = 0, 0, -99, None
        self.asked = set()  # 30 秒从她要完笔、或者「救我」落到她身上的那一刻起算，各算一次
        self.pending_speech=[]
        self.reaction=None
        self.last_words={}

        self.proposed_words = {}
        self.signals = {}
        self.called = []
        self.stall_at = self.progress_key = None
        self.playing_game = False
        self.rung = {}  # 剧情提前敲的铃：节点 → 进房后第几秒
        self.talked = 0  # 芝士门外那段，玩家最后一次私聊他是第几秒
        self.still_at = 0
        self.opened = False  # 他话没说完，玩家就叫他去开
        self.convinced = False  # 第三幕之前就把芝士劝住了
        self.jump_grace = False  # 断点直接跳进第四幕 empty 以后的节点时，补上 empty 那 2 分钟宽限
        self.left_at = None
        self.greeted = ""  # 芝士还没问，他先说了是考研、期末还是来看看
        self.probe = ""
        self.sound = dict(public=0, qbox=0)  # 那声叫，公屏上问过几次，箱子里答到第几步
        self.tainted = self.store.meta.with_name("asked-room").exists()
        self.paid_move = None
        self.order_wait = None
        # 真门用最初进房的时间。直播钟另扣暂停、切屏和存档搁置的时长。
        clock = self.store.meta
        self.paused_ns = json.loads(clock.read_text()).get("paused_ns", 0) if clock.exists() else 0
        self.held_at = None
        self.player_paused = self.minimized = False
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
        for beat, at in (("heart_plea", timing.FIRST_FOCUS - 22), ("cheese_order", 320), ("request", 332), ("rooster", 440), ("visitor", 600),
                         ("archive", 780), ("pardon", 1020), ("lazy", 1080),
                         ("early_bell", 1080), ("returned", 1125), ("knock", 1140), ("woken", 1200),
                         ("taken", 1200), ("round", 1380), ("empty", 1440), ("negotiate", 1500),
                         ("clear", 2880)):
            if beat in w.visited:
                seconds = at
        fresh.rung = {n: 2880 if n == "clear" else 1080 for n in timing.BELLS if n in w.visited}
        fresh.talked = seconds
        fresh.store.write(fresh.store.meta, {"started": time.time_ns() - seconds * 10**9})
        fresh.paused_ns = 0
        fresh.lock = self.lock
        fresh.reset_clock()
        fresh.jump_grace = session.script.beats[w.node].act == "IV"
        self.__dict__.update(vars(fresh))

    def screen_name(self, actor, node, at):
        if actor == "死号借用":
            return self.session.script.tables["borrowed"][node]
        if actor == "群众":
            # 第二幕挑衅、被踢、重连回来的是同一个人
            who = "visitor" if node in ("visitor", "visitor_return") else at
            return f"游客_{Random(f'{self.session.seed}/{who}').randrange(1000, 10000)}"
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
        if node in ("taken", "gone"):
            people["芝士焗饭"] = "dead"
        if flags["split"] and people["27"] == "open":
            people["27"] = "blocked"
        pocket = node in {"pen_wait", "catch_pen", "blackout",
                          "pen", "lit", "called", "ready", "good"}
        camera = ("building" if node in BUILDING else
                  "tablemate" if act == "V" and node != "clear" else
                  "empty" if node in ("empty", "back") else "desk")
        return dict(
            elapsed=int(self.elapsed()), seed=session.seed & 0xffffffff,
            residents=people, saved=bool(flags["saved"]), camera=camera,
            checkpoint=node if node in BUILDING else None,
            mic="rooster" in w.visited and node != "rooster", caught="catch_pen" in w.visited,
            pen="player" if pocket else "desk", spent=bool(flags["spent"]),
            dialogue=list(self.visible_dialogue())[-150:],
        )

    def beat_elapsed(self):
        if self.order_wait is not None:
            return self.order_wait
        return self.play_now() - self.since

    def reset_clock(self):
        self.order_wait = None
        self.drag_started = None
        self.since = self.play_now()
        self.ticket = secrets.token_hex(12)

    @property
    def store(self):
        return Store(Path(os.environ["MOMO_STATE"]) / "story", self.sid)

    @property
    def exited(self):
        return rules.exited(self.session)

    def live_ns(self):
        now = self.held_at[0] if self.held_at else time.time_ns()
        return max(0, now - self.store.started - self.paused_ns)

    def elapsed(self):
        return self.live_ns() / 1e9

    def set_live_time(self, elapsed_ns):
        store = self.store
        started = store.started
        now = self.held_at[0] if self.held_at else time.time_ns()
        self.paused_ns = now - started - elapsed_ns
        store.write(store.meta, dict(started=started, paused_ns=self.paused_ns))

    def play_now(self):
        return self.held_at[1] if self.held_at else time.monotonic()

    def can_pause(self):
        w = self.session.state
        return (not w.away and w.node not in (*timing.GREETING, "removed")
                and self.session.script.beats[w.node].act != "V")

    def hold_player(self, on):
        self.player_paused = on and self.can_pause()
        if self.player_paused:
            self.store.enter()
        self._sync_hold()

    def minimize(self, on):
        # 托盘和播放器可交叠。第一把锁停表，最后一把松开才把同一段时间扣一次。
        self.minimized = on
        self._sync_hold()

    def _sync_hold(self):
        if self.player_paused or self.minimized:
            if self.held_at is None:
                self.held_at = (time.time_ns(), time.monotonic())
        elif self.held_at is not None:
            at, tick = self.held_at
            self.held_at = None
            span = time.monotonic() - tick
            wall_ns = max(0, time.time_ns() - at)
            self.since += span
            if self.left_at is not None:
                self.left_at += span
            if self.drag_started is not None:
                self.drag_started += span
            if self.landed is not None:
                self.landed += wall_ns / 1e9
            store = self.store
            # 打招呼前收进托盘，不应提前建立首次进房时刻。
            if store.meta.exists():
                self.paused_ns += wall_ns
                store.write(store.meta, dict(started=store.started, paused_ns=self.paused_ns))

    @property
    def bell(self):
        return max(self.rung.values(), default=None)

    def ring(self):
        for node in timing.BELLS:
            if node in self.session.state.visited:
                self.rung.setdefault(node, self.elapsed())

    def deadline(self, stall=None):
        return timing.deadline(self.session, stall, bell=self.bell or 0, quiet=self.talked)

    def clock_event(self, kind):
        # 私聊也能触发插话。让页面收到新的演出票据，播完后才能交回执。
        self.report(dict(type=kind, source="clock", message_id=secrets.token_hex(6),
                         origin="clock", confidence=1), None)

    def at_the_door(self):
        """芝士家门外那段：先前那句「去开吧」，轮到他看的时候一起算。"""
        s = self.session
        if s.state.away:
            return
        node = s.state.node
        if node in ("pardon", "downstairs") and self.convinced and not s.state.values["kept"]:
            s.report(dict(type="convince_芝士焗饭", source="dm:芝士焗饭", message_id="convinced",
                          origin="prior/convinced", confidence=1))
        elif node == "knock":
            if self.opened:
                s.report(dict(type="open_door", source="dm:芝士焗饭", message_id="opened",
                              origin="prior/opened", confidence=1))
            elif not s.state.active and self.elapsed() >= self.talked + timing.EXCUSE:
                self.excuse()
        elif node == "hiding" and not s.state.active and self.elapsed() >= self.still_at + timing.STILL:
            self.say_dm("still")

    def sting(self, before):
        """玩家这一步得罪了谁、惊动了谁，那个人马上私聊他一句，好让他明白错在哪。只说一次。"""
        s = self.session
        if s.script.beats[s.state.node].act != "IV":
            return
        for key, text in s.script.tables["stung"].items():
            event, _, who = key.partition(":")
            actor = who or event.split("_")[1]
            if before.get(event) or not s.state.counts.get(event) or s.state.values["state" + actor] == "dead":
                continue
            if actor == "27" and not (s.state.values["saved"] or s.state.values["awake"]):
                continue
            self.push(actor, text)
        for actor in s.state.broken.keys() - self.voided:  # 约好的事作废了，要当场告诉玩家
            self.voided.add(actor)
            if s.state.values["state" + actor] != "dead":
                self.push(actor, s.script.tables["void"][actor])

    def push(self, actor, text):
        for line in text.split("\n"):
            self.session.apply(None, dict(actor=actor, channel="dm:" + actor, text=line))
            self.followups.append(dict(speaker=actor, channel="dm:" + actor, text=line,
                                       at=len(self.session.dialogue), own=True))

    def did(self, actor, channel):
        """他今晚自己主动做过的事。别人不知道提问箱里那条是他投的，他自己知道。"""
        return [
            ("匿名往提问箱投了：" if x["在哪"] == "提问箱" else x["在哪"] + "说了：") + x["话"]
            for x in self.tried.get(actor, []) if channel != "public" or x["在哪"] == "公屏"
        ]

    def reach_out(self):
        """暗号喊早了有人来骂，肯了的人自己把暗号说定。别的开口都由各人自己拿主意，见 wish。返回网页隔几秒再来取。"""
        from . import wish

        s = self.session
        if s.state.away or s.state.node != "negotiate":
            return None
        if self.back_at is None:
            self.back_at = self.elapsed()
            self.weighed = dict.fromkeys(rules.RESIDENTS, max(0, len(s.records) - 6))  # 只看她坐回来前后的动静
        waiting = [wish.POLL] if wish.free(self) else []
        if "lost" not in self.reached and (lost := rules.called_too_soon(s)):
            # 暗号喊早了：等那盏灯又亮起来，看见的人来告诉玩家出了什么事
            left = timing.LAMP_BACK - (self.elapsed() - self.willing.setdefault("lost", self.elapsed()))
            if left > 0:
                waiting.append(left)
            else:
                self.reached.add("lost")
                for actor, line in s.script.tables["early_loss"].items():
                    if timing.private_open(s, actor):
                        self.push(actor, line.format("、".join(lost)))
                        break
        for actor in rules.RESIDENTS:
            if actor in s.state.bound or "bind_" + actor not in s.stage()["choices"] or not timing.private_open(s, actor):
                continue
            # 他肯了。玩家要是没接着约，过一阵他自己来把暗号说定。
            left = timing.OFFER - (self.elapsed() - max(
                self.willing.setdefault(actor, self.elapsed()), self.chatted.get("dm:" + actor, -99)))
            if left > 0:
                waiting.append(left)
                continue
            s.apply(dict(op="choice", name="bind_" + actor))
            self.signals[actor] = "救我"
            self.offered.add(actor)
            self.push(actor, s.script.tables["offer"][actor])
        return min(waiting, default=None)

    def excuse(self):
        """芝士自己骗自己的那两句，只说一次。"""
        if any(e["type"] == "excuse" for e in self.session.stage()["events"]):
            self.say_dm("excuse")
            return True

    def say_dm(self, name):
        self.clock_event(name)
        for text in self.session.script.tables["interruptions"][name].split("\n"):
            self.session.apply(None, dict(actor="芝士焗饭", channel="dm:芝士焗饭", text=text))
        if name == "still":
            self.still_at = self.elapsed()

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

    def stay_out(self):
        """超出当前这拍的宽限，由 Monet 执行来不及回房的后果。"""
        grace = self.session.stage()["grace"]
        self.apply(dict(op="return", elapsed=grace + 1))

    def advance(self):
        if self.minimized:
            return
        s = self.session
        if s.state.away:
            # 只有被踢才等扑脸演完的回执。换房或关窗按同一段现实时间计时。
            allowance = s.stage()["grace"] + (3 if self.outside else 0)
            if time.monotonic() - self.left_at > allowance:
                self.stay_out()
            return
        old = (s.state.node, s.state.active)
        stall = self.fourth_clock()
        if self.deadline(stall) is not None:
            timing.tick(s, self.elapsed(), stall, bell=self.bell or 0, quiet=self.talked)
        self.at_the_door()
        self.reach_out()
        if s.state.node != old[0]:
            self.arrived()
        if old != (s.state.node, s.state.active):
            self.reset_clock()
            self.reconcile()
        if self.landed is not None:
            rules.advance_visits(self.session, int(time.time() - self.landed))

    @property
    def outside(self):
        """被踢出去了，还没回来。"""
        w = self.session.state
        return w.away and w.out

    def room_status(self, stage):
        """离开寞寞的房间。小窗、换机位、切屏都由客户端保留原来那条连接。"""
        w = self.session.state
        return dict(
            joined="hello" in w.visited,
            moli=rules.moli(self.session),
            can_leave=not (
                w.away or w.out or stage["ending"] or stage["critical"]
                or stage["act"] == "V" or w.node == "desync"
            ),
            remaining=max(0, stage["grace"] - (self.play_now() - self.left_at))
            if w.away and not w.out else None,
        )

    def arrived(self):
        self.ring()
        if self.session.state.node in ("knock", "hiding"):
            self.talked = self.still_at = self.elapsed()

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

        silent = [a for a in self.outcome()["broken"] if a not in self.called]

        async def farewell(actor):
            if actor in self.last_words:
                return
            mood = self.session.script.tables["uncalled" if actor in silent else "broken_messages"][actor]
            status = (
                "你答应过一看到口令就退网，可他一直没在公屏喊，所以你没退。不能说他喊过，也别让他再喊。"
                if actor in silent[:1]
                else "你答应过一看到口令就退网，可一直没等到。别的人已经告诉他没喊口令了，你不用再说这件事，也别说他喊过，只说你自己那会儿怎么了。"
                if actor in silent
                else "他在公屏喊了口令，你看见了，但临到头没敢退。"
            )
            out = await speak(
                self,
                actor,
                "dm:" + actor,
                decision="death",
                message="",
                record=False,
                task=status + "你当时的心思：" + secrets.choice(mood.split("\n")) + "。现在用一句话告诉他你为什么没退，只说你当时心里怎么想的，不添别的事。别只发标点，说完就不再吭声。"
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
            stage["quiet_residents"] = [a for a in rules.RESIDENTS if timing.closed(self.session, a)]
        tables = self.session.script.tables
        if node in tables["famous_moments"]:
            stage["famous_moment"] = tables["famous_moments"][node]
        events = {event["type"] for event in stage["events"]}
        stage["controls_available"] = not self.session.state.out and "controls" in events
        stage["screen_available"] = not self.session.state.out and "away_screen" in events
        if node in tables["scene_notes"]:
            stage["scene_note"] = tables["scene_notes"][node]
        if stage["act"] in ("II", "III", "IV"):
            stage["replay_durations"] = rules.replay_catalog(self.session)
            stage["shot_warnings"] = rules.SHOT_WARNINGS
            stage["control_lines"] = tables["control_lines"]
            stage["control_reactions"] = {
                "3": tables["control_3"], "5": tables["control_5"], **tables["control_shared"]
            }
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
            stage["seance"] = tables["seance"]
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
            if name in ("excuse", "still"):
                stage["interruption"] = dict(channel="dm:芝士焗饭", speaker="芝士焗饭",
                                             lines=tables["interruptions"][name].split("\n"))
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
        if node == "paid_action":
            if self.paid_move is None:
                from .turns import recorded_order
                self.paid_move = recorded_order(self.session)
            stage["paid_move"] = self.paid_move
        if node == "cheese_order":
            stage["cheese_spent"] = self.session.state.values["cheese_spent"]
        stage["ticket"] = self.ticket
        stage["live_reaction"]=bool(self.reaction and self.reaction[0]==node)
        stage["remaining"] = (
            max(0, stage["timeout"] - self.beat_elapsed())
            if stage["timeout"] and node not in timing.GREETING  # 这几级由页面停表，到点只听它报
            else None
        )
        stall = self.fourth_clock()
        if stage["act"] == "IV":
            stage["stall_in"] = None if stall is None else max(0, stall - self.elapsed())
            stage["choices"] = [k for k in stage["choices"] if k != "stall"]
        deadline = self.deadline(stall)
        if deadline is not None:
            elapsed = self.elapsed()
            remaining = max(0, deadline - elapsed)
            if node == "shadow_reply":
                remaining = min(remaining, stage["remaining"])
            stage["timeout"] = max(1, int(remaining + 0.999))
            stage["remaining"] = remaining
        stage["soon"] = self.reach_out()  # 没有下一句也要报 None，网页会一直留着上一次的数
        if self.followups:
            stage["followups"] = self.followups.copy()
        if node in timing.NOT_BEFORE:
            stage["not_before"] = max(0, timing.NOT_BEFORE[node] - self.elapsed())
        stage["pomodoro"] = (
            None if node in (*timing.GREETING, "hello", "removed") or stage["act"] == "V" and node != "clear"
            else timing.pomodoro(self.elapsed(), self.bell)
        )
        stage["minimized"] = self.minimized
        if self.can_pause():
            stage["player_paused"] = self.player_paused
        stage["absent"] = node in timing.ABSENT
        if node == "rest":
            stage["guard_old_pen"] = bool(self.session.state.values["kept"])
        w = self.session.state
        # 第几次、因为什么，只有这一份账，跟着这一局的记录存档读档
        if node in ("visitor", "visitor_return"):
            stage["visitor_dm"] = tables["visitor_whisper"]
        if node == "clear" and w.values["penTable"]:
            stage["pen_taunt"] = tables["pen_taunt"]
        if node == "empty":
            stage["pen_tease"] = bool(w.values["penTease"])
        stage["room"] = self.room_status(stage)
        stage["kick"] = dict(counts=dict(w.kicks), times=sum(w.kicks.values()), cause=w.out)
        if self.outside:
            stage["kick"]["remaining"] = max(0, stage["grace"] - (self.play_now() - self.left_at))
        stage["qbox_closed"] = w.values.get("box") == "locked"
        stage["qbox_quota"] = w.values.get("quota", 0)
        stage["qbox_reveal"] = rules.qbox_reveal(self.session)
        stage["comforted27"] = self.comforted27
        access = rules.replay_access(self.session, "player")
        stage["unlocked"] = [rules.REPLAY_IDS[day] for day in access]
        stage["public_replays"] = [rules.REPLAY_IDS[day] for day, mode in access.items() if mode == "公开"]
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
        if stage["act"] in ("III", "IV", "V"):
            stage["saved"] = bool(w.values.get("saved"))
        if node == "dead":
            stage["death"] = self.outcome()
        stage["revision"] = len(self.session.records)
        stage["advances"] = sum(timing.advanced(r["command"]) for r in self.session.records)
        return stage

    def catch_up(self):
        """Count only real time spent away, retaining the remainder of a round."""
        s = self.session
        now = self.play_now()
        while not s.state.away and not s.state.active and self.drag_started is None:
            node = s.state.node
            if self.deadline() is not None and node != "shadow_reply":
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
        outside = self.outside
        ticket = self.ticket
        previous = self.session.state.node
        self.followups.clear()
        self.session.apply(command)
        if self.order_wait is not None and not self.session.state.active:
            self.since = self.play_now() - self.order_wait
            self.order_wait = None
        if command["op"] == "choice" and command["name"] == "zaima":
            if not self.store.enter():
                self.set_live_time(0)
        if self.player_paused and not self.can_pause():
            self.hold_player(False)
        away = self.session.state.away
        if away and self.left_at is None:
            self.playing_game = False
            self.left_at = self.play_now()
        elif outside and not away:
            # 在外面的那段时间不算进这一拍
            gone, self.left_at = self.play_now() - self.left_at, None
            self.since += gone
            if self.stall_at is not None:
                self.stall_at += gone
            if self.session.state.node in ("knock", "refund_wait", "wand_check"):
                # 犯忌讳把她招了回来，芝士门外也就停了
                self.session.apply(dict(op="choice", name="recall"))
        if self.session.state.node != previous:
            self.arrived()
        if self.greeted and self.session.state.node == "welcome":
            # 他早说过了，芝士不再问一遍
            self.session.apply(dict(op="choice", name=self.greeted))
            self.greeted = ""
            self.reaction = (self.session.state.node, [])
        if command["op"] == "return" and not outside:
            self.left_at = None
            # 离场已经撤下原演出。超时只收掉它的尾声，不用 action_settled 推进旧剧情。
            tail = self.session.state.active
            if tail and tail[0] == "draining":
                self.session.apply(dict(op="finish", name=tail[1]))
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
        accepted = self.session.report(event, line)
        if event and event["type"] in ("game_start", "game_end", "dark_done", "dark_lost"):
            self.playing_game = event["type"] == "game_start"
        self.reconcile()
        after = self.session.stage()
        if before["node"] != after["node"]:
            self.reset_clock()
        elif before["active"] != after["active"]:
            # 切回来先演她抬头看的那几秒。点播窗口关着，不能算玩家没开口。
            if after["node"] == "request" and after["active"] and self.order_wait is None:
                self.order_wait = self.beat_elapsed()
            self.ticket = secrets.token_hex(12)
        return accepted

    def snapshot(self):
        return dict(
            memory=self.memory,
            jests=self.jests,
            probe=self.probe,
            sound=self.sound,
            landed=self.landed,
            stall_at=self.stall_at,
            rung=self.rung,
            talked=self.talked,
            still_at=self.still_at,
            opened=self.opened,
            convinced=self.convinced,
            live_ns=self.live_ns(),
            paid_move=self.paid_move if self.session.state.node == "paid_action" else None,
            elapsed=self.beat_elapsed(),
            away_elapsed=self.play_now() - self.left_at
            if self.left_at is not None
            else None,
            pending=list(self.pending.values()),
            answered=self.answered,
            early_questions=self.early_questions,
            greeted=self.greeted,
            reached=sorted(self.reached),
            offered=sorted(self.offered),
            tried=self.tried,
            posted=self.posted,
            voided=sorted(self.voided),
            signals=self.signals,
            proposed_words=self.proposed_words,
            comforted27=self.comforted27,
            results=self.results,
            called=self.called,
        )

    def save(self, slot):
        store = self.store
        store.save(slot, self.session)
        meta = self.snapshot()
        meta["digest"] = sha256(store.slot(slot).read_bytes()).hexdigest()
        store.write(store.root / f"memory-{slot}.json", meta)
        return dict(self.view(), slot=slot)

    def persist(self):
        # 正在玩的一局独立保存。手动档只在点击保存时才动。
        if not self.session.records and not hasattr(self, "_persisted"):
            return
        state = (self.ticket, len(self.session.records), self.player_paused, self.minimized, self.session.seed)
        if state == getattr(self, "_persisted", None) and time.monotonic() - self._saved_at < 30:
            return
        self.store.write(self.store.root / "live.json", dict(
            story=self.session.export(), memory=self.snapshot(), saved_at=time.time(),
            paused=self.player_paused, ticket=self.ticket,
            minimized_at=self.held_at[0] / 1e9 if self.minimized else None,
        ))
        self._persisted = state
        self._saved_at = time.monotonic()

    def resume(self):
        path = self.store.root / "live.json"
        if not path.exists():
            return
        live = json.loads(path.read_text(encoding="utf-8"))
        session = replay(script(), migrate.upgrade(live["story"]))
        meta = live["memory"]
        # 进程重启不继承托盘状态，也不把托盘里的时间追算成离场或上门。
        if live.get("minimized_at") is not None:
            if meta["landed"] is not None:
                meta["landed"] += max(0, time.time() - live["minimized_at"])
        elif meta["away_elapsed"] is not None:
            meta["away_elapsed"] += max(0, time.time() - live["saved_at"])
        self._restore(session, meta, loading=live["paused"], ticket=live["ticket"])

    def restore(self, slot, *, loading=False):
        store = self.store
        raw = store.slot(slot).read_bytes()
        meta = json.loads((store.root / f"memory-{slot}.json").read_text())
        if sha256(raw).hexdigest() != meta["digest"]:
            raise ValueError("memory mismatch")
        session = replay(script(), migrate.upgrade(json.loads(raw, object_pairs_hook=unique)))
        if "live_ns" not in meta:
            meta["live_ns"] = max(0, store.slot(slot).stat().st_mtime_ns - store.started - self.paused_ns)
        return self._restore(session, meta, loading=loading)

    def _restore(self, session, meta, *, loading, ticket=None):
        self._persisted = None
        self.session = session
        self.held_at = None
        self.player_paused = self.minimized = False
        self.paid_move = meta.get("paid_move")
        if session.state.node not in (*timing.GREETING, "removed"):
            if loading:
                self.hold_player(True)
            self.set_live_time(meta["live_ns"])
        self.playing_game = False
        self.stall_at = meta["stall_at"]
        self.rung, self.talked, self.still_at = meta["rung"], meta["talked"], meta["still_at"]
        self.opened, self.convinced = meta["opened"], meta["convinced"]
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
        self.reached, self.offered = set(meta.get("reached", [])), set(meta.get("offered", []))
        self.voided = set(meta.get("voided", []))
        self.willing, self.back_at = {}, None
        self.tried, self.posted = meta["tried"], {int(k): v for k, v in meta["posted"].items()}
        self.weighed, self.weighed_at, self.idled = {}, {}, {}
        self.spoken_row, self.spoken_at, self.moved_at, self.stirring = 0, 0, -99, None
        self.sound = meta["sound"]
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
        self.jests = meta["jests"]
        self.last_react = "none"
        self.cues.clear()
        self.view_now = None
        self.activities.clear()
        self.activity = None
        self.public_moves = []
        self.steam = False
        self.feed.clear()
        self.draft = None
        self.replies.clear()
        self.reset_clock()
        if ticket:
            self.ticket = ticket
        self.since -= meta["elapsed"]
        if session.state.node == "request" and session.state.active:
            self.order_wait = meta["elapsed"]
        self.left_at = (
            time.monotonic() - meta["away_elapsed"]
            if meta["away_elapsed"] is not None
            else None
        )
        self.advance()
        return self.view()


rooms = {}


def room(sid, *, resume=True):
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", sid):
        raise ValueError("invalid session")
    if sid not in rooms:
        new = Room(sid)
        if resume:
            new.resume()
        rooms[sid] = new
    current = rooms[sid]
    current.seen = time.monotonic()
    return current


async def forget(sid):
    current = room(sid, resume=False)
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
