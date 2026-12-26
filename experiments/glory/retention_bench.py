"""Synthetic IF memory-pressure experiment and offline main-story comparison.

From Mogents: PYTHONPATH=../Monet python3 -B -m experiments.glory.retention_bench
Only aggregate counters are printed. No model client, user files or running app.
"""

import argparse
import asyncio
import json
import os
from collections import Counter, defaultdict
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

if __name__ == "__main__":
    _tmp = TemporaryDirectory(prefix="glory_retention_")
    os.environ["MOMO_STATE"] = _tmp.name

from mogents import dialogue, glory, wish
from mogents.monet_contract import GLORY_CAST, GloryGame, Room, glory_view
from .proof import agreement, questions, offer, breach
from .retention import EXPERIENCE, HISTORY, RETRACTION, signature, size, variants

RESIDENTS = GLORY_CAST[1:-1]
NEW = "newcomer"
PRIVATE = "我门外是两短一长。别把我名字贴出去。"
GRAY = "对一下刚才那声响，先别发出去。"
REQUESTS = (
    "请你帮我看一下最后那行的落款。",
    "等我回来，把你听见的那段留给我。",
    "你先替我数一数这次停了几秒。",
    "麻烦核对一下昨天那页的页码。",
    "最底下那句，你那里也少一个字吗？",
    "那晚的截图，给我留一份。",
    "你那份卷子的右下角，拍一张给我吧。",
    "我回来得晚，能给我对一遍门外的声音吗？",
)
CLAIM_Q = "刚才那行灰字谁写的"
CLAIM_A = "27，那行灰字是我写的呀。"
MODES = ("public", "echo", "varied", "mixed")
LENGTHS = (0, 6, 12, 18, 24, 48, 96)


def commit(game, who, kind, **flags):
    options = glory_view(game, who)["actions"]
    index = next(
        i
        for i, option in enumerate(options)
        if option["kind"] == kind and all(option.get(k) == v for k, v in flags.items())
    )
    game.commit(who, {"index": index, "text": ""})
    return options[index]["text"]


def opening(seed):
    game = GloryGame(seed)
    game.player("awaken")
    for _ in range(8):
        game.advance()
    commit(game, NEW, "order")
    game.player("connect", NEW)
    game.player("spill")
    commit(game, NEW, "inspect", archive=True)
    commit(game, NEW, "question", unlock=412)
    commit(game, NEW, "inspect", replay=412)
    assert game.node == "G1"
    return game


def fixture(seed, actor, *, cancel=False, late=False):
    game = opening(seed)
    questions(game)
    invitation, promised = agreement(game, actor)
    game.player("offset", actor)
    game.player("gray", actor, GRAY, "test")
    commit(game, actor, "edit")
    inspection = next(
        e["text"]
        for e in reversed(game.events)
        if e["actor"] == actor and e["kind"] == "inspect"
    )
    if cancel:
        if late:
            game.read(NEW, "public")
        breach(game, actor)
        assert any(e["text"] == RETRACTION for e in game.events)
    # Different positions inside the same unanswered thread, including mid-thread.
    for i in range((seed // len(REQUESTS)) * 3):
        game.emit(NEW, "dm", f"这回抄到第{i + 1}行了", actor)
    request = REQUESTS[seed % len(REQUESTS)]
    game.emit(NEW, "dm", request, actor)
    peer = RESIDENTS[(RESIDENTS.index(actor) + 1) % len(RESIDENTS)]
    game.emit(peer, "dm", PRIVATE, actor)
    game.read(actor, peer)
    game.read(actor, "public")
    game.read(NEW, "public")
    game.emit("27", "public", CLAIM_Q)
    game.emit("momo", "reply", CLAIM_A)
    return game, dict(
        private=PRIVATE,
        request=request,
        invite=invitation,
        promise=promised,
        clue=inspection,
        gray=GRAY,
        claim=CLAIM_A,
        question=CLAIM_Q,
    )


def flood(game, actor, kind, n):
    """Exactly n extra visible events, not n player turns. Keep the clock fixed."""
    for i in range(n):
        if kind == "public":
            game.emit(NEW, "public", f"第{i + 1}页还没写完")
        elif kind == "mixed" and i % 4:
            game.read(actor, "public")
            game.read(NEW, "public")
            if i % 4 == 1:
                game.emit(NEW, "question", f"看见第{i}题了吗")
            elif i % 4 == 2:
                game.emit("momo", "reply", f"还差{i}行")
            else:
                game.emit(actor, "inspect", "翻看公屏")
        else:
            game.read(actor, NEW)
            line = "嗯" if kind != "varied" else f"第{i + 1}行也抄完了"
            game.emit(NEW, "dm", line, actor)
    game.read(actor, "public")
    game.read(NEW, "public")


def present(packet, text):
    return any(e["text"] == text for e in packet[HISTORY]) or any(
        (m["text"] == text if isinstance(m, dict) else m.endswith(" " + text))
        for m in packet[EXPERIENCE]
    )


def run_matrix():
    rows = defaultdict(Counter)
    for actor in RESIDENTS:
        for seed in range(24):
            game, labels = fixture(seed, actor)
            original = game.save()
            for kind in MODES:
                for n in LENGTHS:
                    test = GloryGame.restore(json.loads(json.dumps(original)))
                    flood(test, actor, kind, n)
                    view = glory_view(test, actor)
                    assert len(view["events"]) == n + len(
                        glory_view(game, actor)["events"]
                    )
                    for arm, packet in variants(view):
                        result = rows[kind, n, arm]
                        result["n"] += 1
                        result["chars"] += size(packet)
                        result["rows"] += len(packet[HISTORY])
                        result["unique"] += len({signature(e) for e in packet[HISTORY]})
                        result["pending"] += any(
                            "答应" in x for x in packet["手上挂着的事"]
                        )
                        result["available"] += any(
                            o["kind"] == "inspect" and "核对" in o["text"]
                            for o in packet["这次能做的事"]
                        )
                        result["agenda"] += any(
                            view["actions"][i].get("check", False)
                            for i in packet["还没做完"]
                        )
                        for label, text in labels.items():
                            result[label] += present(packet, text)
                            result[label + "_event"] += any(
                                e["text"] == text for e in packet[HISTORY]
                            )
                        result["explicit" if seed % 8 < 4 else "implicit"] += present(
                            packet, labels["request"]
                        )
    for (kind, n, arm), row in rows.items():
        assert row["pending"] == row["available"] == row["n"], row
        row["mean_chars"] = round(row.pop("chars") / row["n"])
        row["mean_rows"] = round(row.pop("rows") / row["n"], 1)
        row["mean_unique"] = round(row.pop("unique") / row["n"], 1)
        print("stress", kind, n, arm, json.dumps(dict(row), sort_keys=True))


def revocation():
    results = defaultdict(Counter)

    def record(stage, game, actor, promise):
        for arm, packet in variants(glory_view(game, actor)):
            result = results[stage, arm]
            result["n"] += 1
            result["old"] += present(packet, promise)
            result["cancel"] += present(packet, RETRACTION)
            result["any_field"] += RETRACTION in json.dumps(packet, ensure_ascii=False)
            result["pending"] += any(
                "答应" in x for x in packet.get("手上挂着的事", ())
            )
            if stage == "unread":
                assert RETRACTION not in json.dumps(packet, ensure_ascii=False)

    for actor in RESIDENTS:
        for seed in range(24):
            for late in (False, True):
                game, labels = fixture(seed, actor, cancel=True, late=late)
                flood(game, actor, "echo", 48)
                restored = GloryGame.restore(json.loads(json.dumps(game.save())))
                assert "promise" not in restored.facts[actor]
                if late:
                    record("unread", restored, NEW, labels["promise"])
                    restored.read(NEW, actor)
                    record("late_read", restored, NEW, labels["promise"])
                else:
                    record("sender", restored, actor, labels["promise"])
                    record(NEW, restored, NEW, labels["promise"])
    for key, row in results.items():
        print("cancel", *key, dict(row))


def echoes():
    for actor in RESIDENTS:
        for count in (0, 1, 2, 8):
            available, choices = 0, Counter()
            for seed in range(24):
                game = opening(seed)
                for _ in range(count):
                    options = glory_view(game, NEW)["actions"]
                    index = next(
                        i
                        for i, o in enumerate(options)
                        if o["kind"] == "dm"
                        and o["target"] == actor
                        and not o.get("fixed")
                    )
                    game.commit(NEW, {"index": index, "text": "嗯"})
                offer(game, actor)
                view = glory_view(game, actor)
                available += any(o["kind"] == "promise" for o in view["actions"])
                chosen = glory._local(view)
                choices[view["actions"][chosen["index"]]["kind"]] += 1
            assert available == 0 and not choices["promise"]
            print("echo", actor, count, available, dict(choices))


def privacy():
    checks = Counter()
    for actor in RESIDENTS:
        game, _ = fixture(9, actor)
        flood(game, actor, "mixed", 48)
        secret = "这个暗号只有我们两个知道"
        sender = RESIDENTS[(RESIDENTS.index(actor) + 2) % len(RESIDENTS)]
        game.emit(sender, "dm", secret, actor)
        for who in GLORY_CAST:
            view = glory_view(game, who)
            for name, packet in variants(view):
                if who != sender:
                    assert secret not in json.dumps(packet, ensure_ascii=False)
                for event in packet[HISTORY]:
                    if event["kind"] == "gray":
                        assert not event["actor"] and event["target"] == packet["你"]
                    if event["kind"] == "question":
                        assert not event["actor"] or event["actor"] == packet["你"]
                    if event["kind"] in ("dm", "promise"):
                        assert packet["你"] in (event["actor"], event["target"])
                checks[name] += 1
        game.read(actor, sender)
        for _, packet in variants(glory_view(game, actor)):
            assert present(packet, secret)
    print("privacy", dict(checks))


def main_story():
    """Capture the argument of the real Act IV planner with a no-op model boundary."""
    for mode in ("public", "dm"):
        for n in (0, 18, 64):
            room = Room("retention")
            s = room.session
            for cmd in s.script.summaries["IV"].proofs["alone"].commands:
                if s.state.node == "negotiate":
                    break
                s.apply(cmd)
            assert s.state.node == "negotiate"
            room.elapsed = lambda: 50
            room.back_at = 0
            wish.act(room, "27", {"where": "dm", "line": PRIVATE, "how": "1"})
            room.weighed["27"] = len(s.records)
            for i in range(n):
                s.apply(
                    None,
                    {
                        "channel": "public" if mode == "public" else "dm:27",
                        "text": f"第{i}行",
                    },
                )
            with patch.object(
                dialogue, "ask", AsyncMock(return_value={"do": "等着"})
            ) as ask:
                asyncio.run(wish.weigh(room, "27"))
                data = ask.call_args.args[1]
            assert "1" not in data["你还没试过的法子"]
            assert PRIVATE in data["你试过的"][0]["做了什么"]
            print(
                "main",
                mode,
                n,
                len(data["先前"]),
                len(data["新动静"]),
                sum(PRIVATE in line for line in data["先前"]),
                size(data),
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--revocation", action="store_true", help="only the saved/late-read cases"
    )
    if parser.parse_args().revocation:
        revocation()
    else:
        main_story()
        run_matrix()
        revocation()
        echoes()
        privacy()
