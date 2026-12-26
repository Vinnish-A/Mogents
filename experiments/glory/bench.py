"""Reproduce the Glory scheduler and visibility experiment on disposable Monet games.

Run from Mogents as PYTHONPATH=../Monet python3 -B -m experiments.glory.bench
No text from a game or provider is written to disk.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
import math
import os
from statistics import mean
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    # The model usage module reads MOMO_STATE at import time.
    _state = TemporaryDirectory(prefix="glory_bench_")
    os.environ["MOMO_STATE"] = _state.name

from mogents import glory
from mogents.monet_contract import GLORY_CAST, GloryGame, glory_view


def ready(views):
    return [
        v
        for v in views
        if not v["writing"] and any(a["kind"] != "wait" for a in v["actions"])
    ]


def rotate(views, last):
    actors = ready(views)
    if not actors:
        return None
    return min(actors, key=lambda v: last.get(v["actor"], -1))["actor"]


def interrupt(views, last):
    """Greedy replies, then direct messages. The caller must not starve other work."""

    def score(view):
        actor = view["actor"]
        kinds = {a["kind"] for a in view["actions"]}
        newest = view["events"][-1] if view["events"] else {}
        return (
            "reconnect" in kinds,
            bool(kinds & {"accept", "reject", "edit"}),
            "reply" in kinds,
            newest.get("target") == actor and newest.get("kind") == "dm",
            -last.get(actor, -1),
        )

    actors = ready(views)
    return max(actors, key=score)["actor"] if actors else None


def p95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1] if values else None


async def play(seed, schedule, interact, *, mode="local", steps=90):
    game = GloryGame(seed)
    game.player("awaken")
    waiting = Counter()
    longest = 0
    reached = set()
    delays = []
    for _ in range(steps):
        game.advance()
        views = [glory_view(game, a) for a in GLORY_CAST]
        who = schedule(views, game.last)
        now = {v["actor"] for v in ready(views)}
        for a in GLORY_CAST:
            waiting[a] = waiting[a] + 1 if a in now and a != who else 0
        longest = max(longest, max(waiting.values()))
        if who:
            view = next(v for v in views if v["actor"] == who)
            proposal = await glory.propose(view, mode=mode)
            selected = view["actions"][proposal["index"]]
            game.schedule(who, proposal)
            if selected["kind"] != "wait":
                reached.add(who)
        if game.node == "G0b":
            game.player("spill")
            game.player("connect", "newcomer")
        if game.queue:
            # No assumption about door speed in this scheduler-only benchmark.
            game.player("relogin", game.queue[0])
        if game.node in ("G6", "F1"):
            break
        if not game.queue and game.node == "G4b" and not game.knocks:
            game.player("knock")
        if interact and not game.queue and game.node == "G1" and game.tick % 4 == 0:
            if game.tick % 12 == 0:
                # The off-screen deviation may only affect the selected observer.
                game.player("offset", "newcomer")
            # Most recently opened, still valid window. Don't invent a private action.
            if game.drafts:
                target = max(game.drafts, key=lambda a: game.drafts[a]["until"])
                text = "先等等"
                game.player("gray", target, text, await glory.interpret(text))
    pending = {}
    contacts = set()
    counts = Counter()
    for e in game.events:
        k = e["kind"]
        counts[k] += 1
        if k == "gray":
            pending[e["target"]] = e["tick"]
        if k in ("accept", "edit", "reject") and e["actor"] in pending:
            delays.append(e["tick"] - pending.pop(e["actor"]))
        if k == "dm":
            contacts.add((e["actor"], e["target"]))
    return dict(
        entered=game.node == "G6",
        dead_end=game.node == "F1",
        six=len(reached) == 6,
        ticks=game.tick,
        unserved=longest,
        public=counts["public"],
        dm=counts["dm"],
        draft=counts["draft"],
        # This is bidirectional traffic, not proof that anybody understood the reply.
        pairs=sum((b, a) in contacts for a, b in contacts) // 2,
        reply=counts["reply"],
        promise=counts["promise"],
        delays=delays,
        kicked=counts["kick"],
        reconnected=counts["reconnect"],
        suggestions=counts["gray"],
    )


def summarize(rows):
    delays = [x for row in rows for x in row["delays"]]
    n = sum(r["suggestions"] for r in rows)
    return {
        "games": len(rows),
        "entered": sum(r["entered"] for r in rows),
        "dead_ends": sum(r["dead_end"] for r in rows),
        "all_six_acted": sum(r["six"] for r in rows),
        "kicked": sum(r["kicked"] for r in rows),
        "reconnected": sum(r["reconnected"] for r in rows),
        "mean": {
            k: round(mean(r[k] for r in rows), 2)
            for k in ("ticks", "public", "reply", "dm", "draft", "pairs", "promise")
        },
        "p95_longest_unserved": p95([r["unserved"] for r in rows]),
        "gray": {
            "count": n,
            "responses": len(delays),
            "within_two": sum(x <= 2 for x in delays),
            "p95_ticks": p95(delays),
        },
    }


def context_test():
    """Partner recall in long public streams and a metamorphic hidden-source test."""
    methods = {k: Counter() for k in ["full", "recent", "personal"]}
    for depth in range(0, 65, 4):
        g = GloryGame(depth)
        g.player("awaken")
        g.emit("27", "dm", "两下", "cheese")
        g.emit("27", "dm", "三下", "newcomer")
        for reader in ("newcomer", "cheese"):
            g.read(reader, "27")
            g.read(reader, "public")
        g.emit("cheese", "public", "你们也听见了?")
        for i in range(depth):
            g.emit("xiaoman", "public", f"第{i + 1}题")
        for actor in GLORY_CAST:
            v = glory_view(g, actor)
            incoming = list(glory._perceptions(actor, v["events"]))
            for name, rows in [
                ("full", incoming),
                ("recent", incoming[-18:]),
                ("personal", glory.turn_input(v)["你看见的事"]),
            ]:
                counters = methods[name]
                body = json.dumps(rows, ensure_ascii=False)
                counters["calls"] += 1
                counters["events"] += len(rows)
                for message, recipient in [("两下", "cheese"), ("三下", "newcomer")]:
                    if actor in (recipient, "27"):
                        counters["expected"] += 1
                        counters["retained"] += message in body
                    elif message in body:
                        counters["leaks"] += 1
    return {
        name: dict(
            retained=c["retained"],
            expected=c["expected"],
            mean_events=round(c["events"] / c["calls"], 2),
            leaks=c["leaks"],
        )
        for name, c in methods.items()
    }


async def run(start, count, live):
    print(json.dumps({"context": context_test()}), flush=True)
    for interact in (False, True):
        for name, scheduler in [
            ("rotation", rotate),
            ("interrupt", interrupt),
            ("age", glory.choose_actor),
        ]:
            rows = [
                await play(seed, scheduler, interact)
                for seed in range(start, start + count)
            ]
            print(
                json.dumps(
                    dict(
                        mode="local",
                        start=start,
                        schedule=name,
                        gray=interact,
                        result=summarize(rows),
                    )
                ),
                flush=True,
            )
    if live:
        for seed in (3, 7):
            row = await play(seed, glory.choose_actor, False, mode="model", steps=24)
            print(json.dumps(dict(mode="model", seed=seed, **row)), flush=True)


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--start", type=int, default=0)
    args.add_argument("--games", type=int, default=24)
    args.add_argument(
        "--live", action="store_true", help="also run two 24-turn synthetic model games"
    )
    options = args.parse_args()
    asyncio.run(run(options.start, options.games, options.live))
