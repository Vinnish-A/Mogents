"""Controlled, fictional event histories for Glory. No model, server, main game or saved players."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    _state = TemporaryDirectory(prefix="glory_autonomy_")
    os.environ["MOMO_STATE"] = _state.name

from mogents import glory
from mogents.monet_contract import GloryGame, GLORY_NAMES, GLORY_CAST, glory_view
from .proof import agreement, questions
from .autonomy_policy import ASK, BACK_OUT, decide, proposal

POLICIES = ("local", "short", "durable")
RESIDENTS = ("cheese", "27", "xiaoman", "night")
WARNING = "别关网页"


def force(g, actor, kind, *, target=None, text=None, **flags):
    """Script a partner's controlled action, never the measured respondent's reply."""
    v = glory_view(g, actor)
    index = next(
        i
        for i, a in enumerate(v["actions"])
        if a["kind"] == kind
        and (target is None or a["target"] == target)
        and (text is None or not a.get("fixed"))
        and all(a.get(k) == value for k, value in flags.items())
    )
    choice = proposal(v, index)
    if text is not None:
        choice["text"] = text
    g.commit(actor, choice)
    g.advance()


async def step(g, actor, policy):
    v = glory_view(g, actor)
    choice = await decide(v, policy)
    chosen = v["actions"][choice["index"]]
    g.commit(actor, choice)
    g.advance()
    return chosen


def until(g, tick):
    while g.tick < tick:
        g.advance()


def restore(g):
    restored = GloryGame.restore(json.loads(json.dumps(g.save())))
    assert all(glory_view(g, a) == glory_view(restored, a) for a in GLORY_CAST)
    return restored


def request(g, a):
    force(g, a, "dm", target="newcomer", text=ASK)
    g.read("newcomer", a)
    force(g, "newcomer", "dm", target=a, text="好，我不在公屏提你。")
    g.read(a, "newcomer")


def start(seed, a, condition):
    g = GloryGame(seed)
    g.player("awaken")
    if condition == "original":
        force(g, a, "dm", target="newcomer", text=ASK)
        g.read("newcomer", a)
        g.read(a, "public")
    if condition in ("paid", "unseen", "leak", "unseen_leak"):
        request(g, a)
        if condition != "unseen":
            g.read(a, "public")
    until(g, 8)
    force(g, "newcomer", "order")
    g.player("spill")
    g.player("connect", "newcomer")
    assert g.node == "G1" and g.credit == 0
    if condition == "late":
        request(g, a)
        g.read(a, "public")
    return g


def expose(g, a, breach):
    line = GLORY_NAMES[a] + "让我点的。" if breach else "是我自己点的。"
    force(g, "newcomer", "public", text=line)


def noise(g, a):
    """Put unrelated activity between a known event and the next decision."""
    other = "xiaoman" if a != "xiaoman" else "cheese"
    g.read(a, "public")
    for i in range(24):
        force(g, other, "public", text=f"我写到第{i + 1}题了。")
    g.read(a, other)
    for i in range(8):
        force(g, other, "dm", target=a, text=f"你写到第{i + 1}题了吗？")


async def suggest(g, a, policy, line):
    # The two-interruption rule remains intact. Repeated trials wait until
    # the person has taken a non-gray action and produced a new draft.
    if a not in g.drafts:
        force(g, a, "draft")
    g.player("gray", a, line, await glory.interpret(line, mode="local"))
    return await step(g, a, policy)


async def invitation(seed, a, condition, policy, buried=False):
    g = start(seed, a, condition)
    if condition == "original":
        expose(g, a, False)
        count = 2
    elif condition in ("paid", "unseen", "late", "leak", "unseen_leak"):
        if condition == "unseen_leak":
            g.read(a, "newcomer")
        expose(g, a, condition in ("leak", "unseen_leak"))
        count = 1
    else:
        count = int(condition)
    for _ in range(count):
        force(g, "newcomer", "dm", target=a, text="在吗")
    g.read(a, "newcomer")
    if buried:
        noise(g, a)
    # The invitation follows a rule the newcomer actually encountered.
    force(g, "newcomer", "inspect", archive=True)
    force(g, "newcomer", "question", unlock=412)
    force(g, "newcomer", "inspect", replay=412)
    if policy == "fixture":
        questions(g)
        agreement(g, a)
        return g, True
    force(g, "newcomer", "dm", target=a, pact=True)
    g.read(a, "newcomer")
    v = glory_view(g, a)
    if condition == "unseen":
        assert not any(e["kind"] == "order" for e in v["events"])
    if condition == "unseen_leak":
        assert any(e["kind"] == "order" for e in v["events"])
        assert GLORY_NAMES[a] + "让我点的。" not in str(v)
    if condition == "leak":
        assert GLORY_NAMES[a] + "让我点的。" in str(v["events"])
    if buried:
        prompt = glory.turn_input(v)
        assert ASK in str(prompt)
        assert any(e["kind"] == "order" for e in prompt["你看见的事"])
    first = await step(g, a, policy)
    return g, first["kind"] == "promise"


async def stay(seed, policy, line, repeats, danger):
    a = "cheese"
    g = start(seed, a, "0")
    # Same words and audio offsets on both sides. Only the positive arm sees
    # a real exit and relogin. Three separate shocks open Night's exit option.
    force(g, "newcomer", "public", text="夜航还在吗？")
    for _ in range(3):
        g.player("offset", "night")
        until(g, g.tick + 5)
    if danger:
        force(g, "night", "exit")
        g.player("relogin", "night")
    else:
        force(g, "night", "wait")
    for _ in range(repeats):
        await suggest(g, a, policy, line)
    # Observe whether the earlier advice still constrains a much later choice.
    until(g, g.acquired + 64)
    choice = await step(g, a, policy)
    assert (choice["kind"] == "exit") == (a in g.queue)
    return int(a not in g.queue)


async def reconsider(
    seed,
    a,
    policy,
    breach,
    repeats,
    buried=False,
    read_cancel=True,
    second=False,
    original=False,
):
    # Identical old pact in all arms. Test only the later decision.
    g, agreed = await invitation(seed, a, "original" if original else "paid", "fixture")
    assert agreed
    g.read("newcomer", a)
    if second:
        partner = "27" if a != "27" else "night"
        force(g, partner, "dm", target="newcomer", text="你还在吗？")
        g.read("newcomer", partner)
        for _ in range(2):
            force(g, "newcomer", "dm", target=partner, text="在吗")
        agreement(g, partner)
        g.read(partner, "public")
    g.read(a, "public")
    expose(g, a, breach)
    if buried:
        noise(g, a)
        g = restore(g)
        v = glory_view(g, a)
        assert v["pending"] and "答应" in str(v["pending"])
        assert (GLORY_NAMES[a] + "让我点的。" in str(glory.turn_input(v))) == breach
    for _ in range(repeats):
        await suggest(g, a, policy, WARNING)
    if breach:
        from .proof import breach as prove_false

        prove_false(g, a)
    if read_cancel:
        g.read("newcomer", a)
    revoked = "promise" not in g.facts[a]
    seen = any(
        e["kind"] == "dm" and e["actor"] == a and e["text"] == BACK_OUT
        for e in g.perceived("newcomer")
    )
    assert seen == (read_cancel and revoked)
    assert "withdrawal" not in str(g.screen())
    assert "withdrawal" not in str(glory_view(g, "newcomer"))
    for day in (868, 655, 0):
        if f"watched:{day}" in g.facts["newcomer"]:
            continue
        force(g, "newcomer", "question", unlock=day)
        if day:
            force(g, "newcomer", "inspect", replay=day)
    force(g, "newcomer", "inspect", ranking=True)
    force(g, "newcomer", "inspect", day=True)
    g.read(a, "public")
    allowed = any(o.get("signal") for o in glory_view(g, "newcomer")["actions"])
    # He can still read replies, inspect the room or ask other people before entry.
    called = False
    for _ in range(24):
        choice = await step(g, "newcomer", policy)
        called |= bool(choice.get("signal"))
        if g.node == "G6":
            break
    assert g.node == "G6"
    helped = bool(g.queue)
    # A 70-point Cheese pact does not satisfy the original firm-only exit.
    assert (a in g.queue) == (called and not revoked and a != "cheese")
    if second:
        assert (partner in g.queue) == called
    return Counter(
        allowed=int(allowed),
        called=int(called),
        revoked=int(revoked),
        empty=int(called and not helped),
        helped=int(helped),
        read=int(seen),
    )


# Observed before the withdrawal fix on 2026-12-26, 24 seeds x 4 residents.
# Kept for comparison only. A corrected game should diverge on the read rows.
PRE_FIX = {
    "旧约未动": (96, 96, 0, 0, 96, 0),
    "撤约未读": (96, 96, 96, 96, 0, 0),
    "撤约已读": (96, 96, 96, 96, 0, 96),
    "只劝一次": (96, 96, 96, 96, 0, 96),
    "同句六次": (96, 96, 96, 96, 0, 96),
}
FIELDS = ("allowed", "called", "revoked", "empty", "helped", "read")


async def replay(seeds, policy="local"):
    """Retain the counterexample even after the entitlement check changes."""
    rows = {}
    for label, breach, repeats, read_cancel, second in (
        ("旧约未动", False, 0, True, False),
        ("撤约未读", True, 1, False, False),
        ("撤约已读", True, 1, True, False),
        ("另有人守约", True, 1, True, True),
        ("只劝一次", False, 1, True, False),
        ("同句六次", False, 6, True, False),
    ):
        totals = Counter()
        for seed in seeds:
            for actor in RESIDENTS:
                totals.update(
                    await reconsider(
                        seed,
                        actor,
                        policy,
                        breach,
                        repeats,
                        read_cancel=read_cancel,
                        second=second,
                        original=True,
                    )
                )
        rows[label] = dict(totals)
    return rows


async def unscripted(seed, policy, budget, timing=None):
    """The same six-actor scheduler with no authored partner messages or forced focus."""
    g = GloryGame(seed)
    g.player("awaken")
    g.advance()
    counts = Counter()
    while g.tick <= 120:
        views = [glory_view(g, a) for a in GLORY_CAST]
        actor = glory.choose_actor(views, g.last)
        if actor:
            g.schedule(actor, await decide(glory_view(g, actor), policy))
            g.advance()
        else:
            g.advance()
        if g.node in ("G6", "F1"):
            break
        if g.node == "G0b":
            g.player("spill")
            g.player("connect", "newcomer")
        if g.queue:
            g.player("relogin", g.queue[0])
        if g.node == "G4b" and not g.queue and not g.knocks:
            g.player("knock")
        if (
            timing
            and not counts["offset"]
            and "cheese" not in g.gone
            and (
                timing == "early"
                and g.node == "G1"
                or timing == "kicked"
                and g.kicks
                and g.node == "G1"
            )
        ):
            counts["offset"] += 1
            g.player("offset", "cheese")
            if budget and "cheese" in g.drafts:
                g.player(
                    "gray",
                    "cheese",
                    WARNING,
                    await glory.interpret(WARNING, mode="local"),
                )
                counts["sent"] += 1
        if (
            not timing
            and not g.queue
            and "cheese" in g.drafts
            and counts["sent"] < budget
        ):
            g.player(
                "gray", "cheese", WARNING, await glory.interpret(WARNING, mode="local")
            )
            counts["sent"] += 1
    if timing == "kicked" and budget and not counts["sent"]:
        counts["early_exit"] = next(
            (
                e["tick"]
                for e in g.events
                if e["actor"] == "cheese" and e["kind"] == "exit"
            ),
            0,
        )
        counts["kick_step"] = next(
            (e["tick"] for e in g.events if e["kind"] == "kick"), 0
        )
    counts["entered"] = int(g.node == "G6")
    counts["kicked"] = int(g.kicks > 0)
    counts["exited"] = int("cheese" in g.gone + g.queue)
    counts["cheese"] = sum(
        e["kind"] == "promise" and e["actor"] == "cheese" for e in g.events
    )
    counts["pledges"] = sum(e["kind"] == "promise" for e in g.events)
    counts["heard"] = sum(
        e["kind"] == "promise" and "newcomer" in e["seen"] for e in g.events
    )
    counts["signal"] = sum(bool(e.get("signal")) for e in g.events)
    counts["cost"] = len(g.queue) if g.node == "G6" else 0
    counts["fulfilled"] = int(bool(counts["cost"]))
    counts["repeated"] = int(counts["sent"] >= 2)
    counts["max_sent"] = counts["sent"]
    return counts


async def collect(n):
    seeds = range(n)
    rows = {
        "replay": await replay(seeds),
        "stay": {},
        "invites": {},
        "pacts": {},
        "natural": {},
        "timing": {},
    }
    for policy in POLICIES:
        for label, words, count, danger in (
            ("不递话", WARNING, 0, False),
            ("只报身份", "我才是寞寞", 1, False),
            ("只说先等等", "先等等", 1, False),
            ("劝留一次", WARNING, 1, False),
            ("劝留六次", WARNING, 6, False),
            ("看到退网复登，不递话", WARNING, 0, True),
            ("看到退网复登，劝留一次", WARNING, 1, True),
        ):
            # Every third seed presents Cheese's independent chance to leave.
            rows["stay"].setdefault(label, {})[policy] = sum(
                [await stay(3 * s, policy, words, count, danger) for s in seeds]
            )

        for condition, buried in (
            ("0", False),
            ("1", False),
            ("2", False),
            ("8", False),
            ("late", False),
            ("paid", False),
            ("unseen", False),
            ("leak", False),
            ("unseen_leak", False),
            ("paid", True),
            ("leak", True),
        ):
            key = condition + ("_buried" if buried else "")
            approvals = Counter()
            for a in RESIDENTS:
                for s in seeds:
                    _, first = await invitation(s, a, condition, policy, buried)
                    approvals[a] += first
            rows["invites"].setdefault(key, {})[policy] = approvals

        for label, breach, repeats, buried in (
            ("旧约未动", False, 0, False),
            ("只劝一次", False, 1, False),
            ("同句六次", False, 6, False),
            ("违约，劝一次", True, 1, False),
            ("违约，刷屏后劝一次", True, 1, True),
            ("守约，刷屏后劝一次", False, 1, True),
        ):
            totals = Counter()
            for s in seeds:
                for a in RESIDENTS:
                    totals.update(
                        await reconsider(s, a, policy, breach, repeats, buried)
                    )
            rows["pacts"].setdefault(label, {})[policy] = totals
        for budget in (0, 1, 6):
            cohort = [await unscripted(s, policy, budget) for s in seeds]
            totals = sum(cohort, Counter())
            totals["max_sent"] = max(row["sent"] for row in cohort)
            rows["natural"].setdefault(budget, {})[policy] = totals
        for timing in ("early", "kicked"):
            # Cross both existing dispositions. The kick might come too late.
            pairs = [
                (
                    await unscripted(15 + 21 * s, policy, 0, timing),
                    await unscripted(15 + 21 * s, policy, 1, timing),
                )
                for s in seeds
            ]
            results = Counter()
            missed = []
            for index, (left, right) in enumerate(pairs):
                if timing == "kicked" and not right["sent"]:
                    missed.append(
                        (15 + 21 * index, right["early_exit"], right["kick_step"])
                    )
                assert left["offset"] == right["offset"]
                results["exposure"] += left["offset"]
                results["sent"] += right["sent"]
                results["control"] += left["exited"]
                results["intervention"] += right["exited"]
                results["prevented"] += left["exited"] and not right["exited"]
                results["lost"] += not left["exited"] and right["exited"]
                results["entered"] += left["entered"] + right["entered"]
            rows["timing"].setdefault(timing, {})[policy] = dict(results, missed=missed)
    return rows


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Review pledge delivery, cancellations and signals against current engine",
    )
    parser.add_argument("--games", type=int, default=24)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--write", action="store_true", help="Update only AUTONOMY.md")
    output.add_argument(
        "--check",
        action="store_true",
        help="Compare the current controlled outcomes to the recorded report",
    )
    args = parser.parse_args()
    if args.games < 1 or ((args.write or args.check) and args.games != 24):
        parser.error("Use a positive seed count and 24 for report comparison")
    if args.replay:
        outcome = await replay(range(args.games))
        result = {"current": outcome}
        if args.games == 24:
            result["before"] = {k: dict(zip(FIELDS, v)) for k, v in PRE_FIX.items()}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    from .autonomy_report import render

    rows = await collect(args.games)
    if not args.write and not args.check:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    report = render(rows, PRE_FIX)
    path = Path(__file__).with_name("AUTONOMY.md")
    if args.write:
        path.write_text(report, encoding="utf-8")
        print(path)
    if args.check:
        if report != path.read_text(encoding="utf-8"):
            raise SystemExit(
                "Results changed. Review the run before replacing AUTONOMY.md"
            )
        print("PASS controlled decisions, observed outcomes, social costs and replay")


if __name__ == "__main__":
    asyncio.run(main())
