"""Read-only realism checks on fresh games. No model, real session or live server."""

from __future__ import annotations

from collections import Counter
import asyncio
import json
import os
from tempfile import TemporaryDirectory
from .isolated import isolated_host, seed_room

if __name__ == "__main__":
    _state = TemporaryDirectory(prefix="glory_audit_")
    os.environ["MOMO_STATE"] = _state.name

from mogents import glory
from mogents.monet_contract import GLORY_CAST, GloryGame, glory_view


def room(seed=0):
    game = GloryGame(seed)
    game.player("awaken")
    return game


async def tick(g):
    g.advance()
    views = [glory_view(g, a) for a in GLORY_CAST]
    actor = glory.choose_actor(views, g.last)
    if actor is not None:
        g.schedule(actor, await glory.propose(glory_view(g, actor), mode="local"))
    if g.node == "G0b":
        g.player("spill")
        g.player("connect", "newcomer")
    if g.queue:
        g.player("relogin", g.queue[0])
    if g.node == "G4b" and not g.queue and not g.knocks:
        g.player("knock")


async def sample(n=24):
    count = Counter()
    first = set()
    openings = set()
    reactions = set()
    for seed in range(n):
        g = room(seed)
        for _ in range(90):
            await tick(g)
            if g.node == "G6":
                break
        count["games"] += 1
        rows = g.events
        first.add(tuple(e["actor"] for e in rows[:5]))
        openings.add(tuple((e["actor"], e["kind"], e["text"]) for e in rows[:5]))
        edits = [e for e in rows if e["kind"] == "draft"]
        count["drafts"] += len(edits)
        count["draft_first_five"] += sum(e["kind"] == "draft" for e in rows[:5])
        count["promise"] += sum(e["kind"] == "promise" for e in rows)
        count["several_promises"] += sum(e["kind"] == "promise" for e in rows) > 1
        history = {}
        last = {}
        for e in rows:
            kind = e["kind"]
            if kind not in {"public", "reply", "dm"}:
                continue
            pair = (e["actor"], e["text"])
            count["speech"] += 1
            count["duplicate"] += pair in history
            count["rapid_duplicate"] += e["tick"] - last.get(pair, -100) <= 10
            if pair in history and e.get("pact") and e["target"] != history[pair]:
                count["pact_repeat"] += 1
            history[pair] = e["target"]
            last[pair] = e["tick"]
            if (
                kind == "dm"
                and e["target"] != "momo"
                and e["text"].startswith("寞寞，")
            ):
                count["wrong_addressee"] += 1
            if "截了图" in e["text"] and not any(
                event["kind"] == "screenshot" and event["tick"] < e["tick"]
                for event in rows
            ):
                count["unverified_screenshot"] += 1
            if e["actor"] == "momo":
                reactions.add(e["text"])
    return {
        **count,
        "unique_first_actor_sequences": len(first),
        "unique_first_events": len(openings),
        "unique_momo_replies": len(reactions),
    }


async def bluff_trials(n=24):
    """Compare who receives one identical claim. Leave all responses to the scheduler."""
    results = {}
    for actor in ("27", "cheese"):
        counts = Counter()
        for seed in range(n):
            g = room(seed)
            g.player("offset", actor)
            g.player("gray", actor, "我才是寞寞", "identity")
            for _ in range(10):
                await tick(g)
            stage = g.perceived("momo")
            counts["public"] += any(
                e["kind"] == "public" and "灰字" in e["text"] for e in stage
            )
            counts["claimed"] += any(
                e["kind"] == "reply" and "灰字是我写的" in e["text"] for e in stage
            )
            counts["bluffed"] += any(
                e["kind"] == "reply" and "念给大家听" in e["text"] for e in stage
            )
            counts["asked"] += any(
                e["kind"] == "question" and "认下的" in e["text"] for e in stage
            )
            counts["denied"] += any(
                e["kind"] == "reply" and "不是我写的" in e["text"] for e in stage
            )
            counts["leaks"] += any("我才是寞寞" in e["text"] for e in stage)
        results[actor] = counts
    return results


async def paired():
    """Hold the actor/channel/authority constant and vary only human-readable content."""
    results = {}
    for reader, channel, source, recipient in [
        ("night", "dm", "newcomer", "night"),
        ("27", "dm", "newcomer", "27"),
        ("momo", "public", "newcomer", ""),
    ]:
        different = 0
        for seed in range(24):
            choices = []
            for message in ("你那边听见几下？", "你认识小林吗？"):
                game = room(seed)
                if channel == "dm":
                    game.read(reader, source)
                game.emit(source, channel, message, recipient)
                v = glory_view(game, reader)
                ch = await glory.propose(v, mode="local")
                a = v["actions"][ch["index"]]
                choices.append((a["kind"], a["target"], ch["text"]))
            different += choices[0] != choices[1]
        results[reader] = different
    return results


def visibility():
    g = room()
    start = {a: glory.turn_input(glory_view(g, a)) for a in GLORY_CAST}
    g.emit("27", "dm", "只给芝士的合成记录", "cheese")
    g = GloryGame.restore(json.loads(json.dumps(g.save())))
    unread_content = "只给芝士的合成记录" in str(
        glory.turn_input(glory_view(g, "cheese"))
    )
    g.read("cheese", "27")
    after = {a: glory.turn_input(glory_view(g, a)) for a in GLORY_CAST}
    changed = [a for a in GLORY_CAST if after[a] != start[a]]
    g.emit("newcomer", "question", "合成匿名问题")
    screen = next(e for e in g.screen()["events"] if e["kind"] == "question")
    question = next(
        e for e in glory_view(g, "momo")["events"] if e["kind"] == "question"
    )
    # A person reading a private message has not necessarily seen all other tabs.
    g.emit("xiaoman", "public", "同时发生的公屏")
    seen_immediately = [
        a
        for a in GLORY_CAST
        if any(e["text"] == "同时发生的公屏" for e in glory_view(g, a)["events"])
    ]
    old = room()
    old.emit("cheese", "public", "开头那个问题")
    old.emit("momo", "reply", "那句算我写的")
    for i in range(24):
        old.emit("newcomer", "public", "问题" + str(i))
        old.emit("momo", "reply", "回答" + str(i))
    kept = "那句算我写的" in str(glory.turn_input(glory_view(old, "momo")))
    return dict(
        unread_content=unread_content,
        dm_visible_to=changed,
        question_author_on_screen=bool(screen["actor"]),
        question_author_for_momo=bool(question["actor"]),
        public_seen_immediately=len(seen_immediately),
        oldest_reply_kept=kept,
    )


async def empty_room():
    game = room(2)
    a = glory.turn_input(glory_view(game, "night"))
    for _ in range(20):
        game.advance()
        v = glory_view(game, "night")
        wait = next(i for i, move in enumerate(v["actions"]) if move["kind"] == "wait")
        game.commit("night", {"index": wait, "text": ""})
    b = glory.turn_input(glory_view(game, "night"))
    return dict(identical_wait_context=a == b)


def local_http():
    # Same ASGI route used by the browser. No process, port or network access.
    from fastapi.testclient import TestClient

    with isolated_host() as host, TestClient(host.app) as c:
        with seed_room(host, 3):
            state = c.post("/api/glory").json()
        sid = state["sid"]

        def send(op, target="", text=""):
            nonlocal state
            result = c.post(
                "/api/glory/" + sid,
                json=dict(op=op, target=target, text=text, revision=state["revision"]),
            )
            result.raise_for_status()
            state = result.json()

        send("awaken")
        for text in ["我才是寞寞", "对账", "保密", "把笔交给我", "别关网页"]:
            for _ in range(15):
                send("offset", "newcomer")
                if "newcomer" in state["drafts"]:
                    break
                send("tick")
            assert "newcomer" in state["drafts"] and not state["spilled"]
            send("gray", "newcomer", text)
            send("tick")
        pre_order = (
            state["node"],
            any(e["text"] == "见了面，我把笔给你。" for e in state["events"]),
        )
        restored = c.get("/api/glory/" + sid).json()
        return dict(before_order=pre_order, restored=restored == state)


async def main():
    print(
        json.dumps(
            {
                "natural": await sample(),
                "changed_by_message_content": await paired(),
                "visibility": visibility(),
                "wait": await empty_room(),
            },
            ensure_ascii=False,
        )
    )
    print(json.dumps(local_http(), ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
