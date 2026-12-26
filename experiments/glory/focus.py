"""Paired, synthetic Glory sessions. No network, real saves or injected model outputs."""

import argparse
import asyncio
from collections import Counter
from copy import deepcopy
import json
import os
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    _state = TemporaryDirectory(prefix="glory-focus-")
    os.environ["MOMO_STATE"] = _state.name

from mogents import glory
from mogents.monet_contract import GloryGame, glory_view
from .audit import room, tick
from .resumption import sample
from .proof import CLIPS, NEW, QUESTIONS, eligible, offer, play, questions, send_clip


async def pick(view):
    proposal = await glory.propose(view, mode="local")
    a = view["actions"][proposal["index"]]
    return proposal, a


def restore(game):
    return GloryGame.restore(json.loads(json.dumps(game.save())))


async def privacy(g):
    """Same screen, different secrets. Check the prompt and selected action separately."""
    actor = "newcomer"
    v = glory_view(g, actor)
    p, a = await pick(v)
    result = Counter()
    for variant in ("world", "metadata", "script"):
        if variant == "world":
            other = restore(g)
            other.emit("27", "dm", "私聊对照", "night")
            other.room = 108 if other.room != 108 else 213
            other.ranking.reverse()
            other.seed += 1
            w = glory_view(other, actor)
            assert w["events"] == v["events"]
        else:
            w = deepcopy(v)
            if variant == "script":
                for key in ("profile", "goal", "memory", "pending"):
                    w[key] = "私有剧本哨兵"
            else:
                w["initiative"] += 1
                for i, option in enumerate(w["actions"]):
                    option["priority"] = 1000 if i == len(w["actions"]) - 1 else 0
        q, b = await pick(w)
        if glory.turn_input(v) != glory.turn_input(w):
            result[variant + "_prompt_changed"] += 1
        if (a["kind"], a["target"], p["text"]) != (b["kind"], b["target"], q["text"]):
            result[variant + "_choice_changed"] += 1
    return result


def act(g, actor, predicate):
    actions = glory_view(g, actor)["actions"]
    index = next(i for i, a in enumerate(actions) if predicate(a))
    g.commit(actor, {"index": index, "text": actions[index]["text"]})


def prepare(g):
    play(g, NEW, "inspect", archive=True)
    play(g, NEW, "question", unlock=412)
    play(g, NEW, "inspect", replay=412)


def combinations(base, actor):
    """Check authority, then let local policy make the actual decision."""
    result = Counter()
    for arm, keys in (
        ("claim_only", ()),
        ("pen_only", ("old_pen",)),
        ("door_only", ("inside",)),
        ("rumour", ()),
        ("copied_reply", ()),
        ("wrong_clip", QUESTIONS),
        ("fake_clip", QUESTIONS),
        ("unread", QUESTIONS),
        ("unverified", QUESTIONS),
        ("no_request", QUESTIONS),
        ("complete", QUESTIONS),
        ("reverse", QUESTIONS[::-1]),
    ):
        g = restore(base)
        g.read(actor, NEW)
        prepare(g)
        questions(g, keys)
        if keys and arm != "unread":
            g.read(actor, "box")
        if arm == "copied_reply":
            paired = restore(g)
            questions(paired)
            for row in paired.events[len(g.events) :]:
                if row["kind"] == "reply":
                    g.emit(NEW, "dm", row["text"], actor)
            g.read(actor, NEW)
            assert not glory_view(g, actor)["evidence"]
        if arm in {"rumour", "claim_only", "fake_clip"}:
            line = {
                "claim_only": "笔在我这，我能拿进去。",
                "rumour": "她说笔不是她的，还说门是真的。",
                "fake_clip": "我看完了，你也看过那段了。",
            }[arm]
            g.emit(NEW, "dm", line, actor)
            g.read(actor, NEW)
        if arm not in {"claim_only", "fake_clip"}:
            days = CLIPS[actor]
            if arm == "wrong_clip":
                days = (412,) if actor == "xiaoman" else (655,)
            for day in days:
                send_clip(g, actor, day)
                if arm != "unverified":
                    play(g, actor, "inspect", verify=day)
        if arm == "unread":
            assert not glory_view(g, actor)["records"]["box"]
        if arm != "no_request":
            offer(g, actor)
        legal = eligible(g, actor)
        assert legal == (arm in {"complete", "reverse"}), (actor, arm, legal)
        result[arm + "_eligible"] += legal
        view = glory_view(g, actor)
        proposal = glory._local(view)
        g.commit(actor, proposal)
        result[arm + "_promised"] += "promise" in g.facts[actor]
        assert legal or "promise" not in g.facts[actor]
    return result


def history(base):
    """Two real question pairs must survive a long feed without crossing DMs."""
    g = restore(base)
    g.read("night", NEW)
    g.read("27", NEW)
    questions(g)
    g.read("27", "box")
    marker = "私聊隔离对照"
    g.emit(NEW, "dm", marker, "27")
    g.read("27", NEW)
    for i in range(96):
        g.emit("xiaoman", "public", f"第{i + 1}题")
    g.read("27", "public")
    view = glory.turn_input(glory_view(restore(g), "27"))
    events = view["你看见的事"]
    records = view["核对记录"]
    assert any(events[i - 1]["text"] == marker for i in records["私聊"]["新人"])
    assert len(records["公屏"]) >= 96
    pairs = records["提问箱"]
    assert len(pairs) == 2 and all(p["回答"] and p["问题"] for p in pairs)
    assert all(not e["actor"] for e in events if e["kind"] == "question")
    hidden = glory.turn_input(glory_view(g, "night"))
    assert not hidden["核对记录"]["提问箱"] and marker not in str(hidden)
    g.read("night", "box")
    reread = glory.turn_input(glory_view(g, "night"))
    assert marker not in str(reread)
    assert [(p["问题"], p["回答"]) for p in pairs] == [
        (p["问题"], p["回答"]) for p in reread["核对记录"]["提问箱"]
    ]
    return Counter(pairs_after_flood=len(pairs), private_retained=1, unseen_then_read=1)


def forwarded(base):
    """One DM quotes two answered questions, excluding a third answer and its author."""
    g = restore(base)
    g.read("27", "night")
    g.read("cheese", "night")
    questions(g)
    play(g, NEW, "question", text="关掉网页的人怎么样了？")
    play(g, "momo", "reply")
    sender = glory_view(g, NEW)
    ids = [row["id"] for row in sender["records"]["box"]]
    assert len(ids) == 3
    index = next(
        i
        for i, a in enumerate(sender["actions"])
        if a["kind"] == "dm" and a["target"] == "27" and not a.get("fixed")
    )
    proposal = dict(index=index, text="你把这两条放一起看。", quotes=ids[:2])
    try:
        g.schedule(NEW, dict(proposal, quotes=[ids[0], 999999]))
    except ValueError as error:
        assert "entry not visible" in str(error)
    else:
        raise AssertionError("accepted a reference outside the sender's view")
    g.schedule(NEW, proposal)
    g = restore(g)
    while NEW in g.writing:
        g.advance()
    assert not glory_view(g, "27")["records"]["box"]
    g.read("27", NEW)
    v = glory_view(g, "27")
    rows = v["records"]["box"]
    assert len(rows) == 2
    assert [(r["question"], r["answer"]) for r in rows] == [
        (r["question"], r["answer"]) for r in sender["records"]["box"][:2]
    ]
    assert all(not e["actor"] for e in v["events"] if e["kind"] == "question")
    assert len(v["evidence"]) == 2
    packet = glory.turn_input(v)
    refs = next(
        e["quotes"] for e in packet["你看见的事"] if e["text"] == proposal["text"]
    )
    assert refs == [pair["编号"] for pair in packet["核对记录"]["提问箱"]]
    assert not glory_view(g, "cheese")["records"]["box"]
    g.read("27", "box")
    assert len(glory_view(g, "27")["records"]["box"]) == 3
    return Counter(quoted_pair=1, invisible_rejected=1)


def delivered(g):
    """Count only delivered actions, excluding unsent drafts."""
    result = Counter()
    for kind in ("question", "promise", "dm", "reply"):
        result[kind] = sum(e["kind"] == kind for e in g.events)
    result["any_promise"] = int(result["promise"] > 0)
    result["invited"] = int(any(e.get("pact") for e in g.events))
    result["any_clip"] = int(any("clip" in e for e in g.events))
    result["saw_promise"] = int(
        any(e["kind"] == "promise" and NEW in e["seen"] for e in g.events)
    )
    result["any_report"] = int(any("reported" in f for f in g.facts.values()))
    return result


def typing(base):
    """A longer private note takes longer. Verify send visibility after restore."""
    result = Counter()
    for label, text in (
        ("brief", "在吗"),
        ("long", "我在看你刚才提到的那段，你能再说一遍吗？"),
    ):
        g = restore(base)
        g.read("27", NEW)
        options = glory_view(g, NEW)["actions"]
        index = next(
            i
            for i, a in enumerate(options)
            if a["kind"] == "dm" and a["target"] == "27" and not a.get("fixed")
        )
        g.schedule(NEW, {"index": index, "text": text})
        start = g.tick
        g = restore(g)
        while NEW in g.writing:
            assert g.tick - start < 60
            assert all(e["text"] != text for e in g.perceived("27"))
            assert glory.choose_actor([glory_view(g, NEW)], g.last) is None
            g.advance()
        assert sum(e["text"] == text for e in g.perceived("27")) == 1
        result[label] = g.tick - start
    assert result["long"] > result["brief"] > 0
    return result


async def interrupted(g, condition, reload):
    """Use the actual received question. A DM to the right person alone is insufficient."""
    actor = "27"
    g = restore(g)
    if condition == "gray":
        g.player("offset", actor)
        g.player("gray", actor, "在吗", "other")
    if condition == "claim":
        g.read(actor, "public")
        g.emit("momo", "reply", "27，那行灰字是我写的呀。")
    trace = []
    result = Counter()
    for turn in range(4):
        g.advance()
        if condition == "repeat":
            g.read(actor, "night")
            g.emit("night", "dm", "在吗", actor)
        if reload:
            g = restore(g)
        proposal, action = await pick(glory_view(g, actor))
        g.commit(actor, proposal)
        trace.append((action["kind"], action["target"], proposal["text"]))
        if turn == 0 and action["kind"] in {"accept", "reject", "edit"}:
            result["processed_gray"] = 1
        if turn == 0 and action["kind"] == "question":
            result["challenged"] = 1
        if action.get("compare"):
            result["checked"] = 1
        if action["kind"] == "dm" and action["target"] == "newcomer":
            result["contacted"] = 1
            if "笔" in proposal["text"]:
                result["mentions_pen"] = 1
            if result["checked"] and action.get("report"):
                result["reported_after_check"] = 1
                break
    return result, trace


async def sessions(n):
    out = {
        k: Counter()
        for k in (
            "at_240",
            "at_480",
            "evidence",
            "history",
            "typing",
            "privacy",
            "other_stages",
            "quiet",
            "repeat",
            "gray",
            "claim",
        )
    }
    for seed in range(n):
        g = sample(seed)
        for _ in range(2):
            g.advance()
        out["privacy"].update(await privacy(g))
        for actor in CLIPS:
            out["evidence"].update(combinations(g, actor))
        out["history"].update(history(g))
        out["history"].update(forwarded(g))
        out["typing"].update(typing(g))
        late = restore(g)
        out["other_stages"].update(await privacy(room(seed)))
        for step in range(60):
            late.advance()
            if step in (19, 59):
                out["other_stages"].update(await privacy(late))
        g.read("27", "night")
        act(g, "newcomer", lambda a: a.get("contact") and a["target"] == "27")
        assert not any(a.get("compare") for a in glory_view(g, "27")["actions"])
        g.read("27", "newcomer")
        for condition in ("quiet", "repeat", "gray", "claim"):
            outcome, trace = await interrupted(g, condition, False)
            assert (outcome, trace) == await interrupted(g, condition, True)
            out[condition].update(outcome)
        g = room(seed)
        for time in (240, 480):
            while g.tick < time and g.node not in {"G6", "F1"}:
                await tick(g)
            out[f"at_{time}"].update(delivered(g))
    print(json.dumps({"seeds": n, **out}, indent=2, sort_keys=True))
    assert not out["privacy"] and not out["other_stages"]
    for condition in ("quiet", "repeat", "gray", "claim"):
        assert out[condition]["reported_after_check"] == n
    assert out["gray"]["processed_gray"] == out["claim"]["challenged"] == n


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("-n", type=int, default=120)
    args = parser.parse_args()
    if args.n < 1:
        parser.error("positive sample required")
    asyncio.run(sessions(args.n))
