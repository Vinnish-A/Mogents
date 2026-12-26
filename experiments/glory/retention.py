"""Offline counterfactuals. Only reorder the allocation of an actor's visible history."""

import json
import re
from collections import defaultdict

from mogents import glory
from mogents.monet_contract import GLORY_NAMES

HISTORY = "你看见的事"
EXPERIENCE = "先前的经历"
REQUEST = re.compile("替我|帮我|请你|麻烦|能不能|记得|你先|等我|要是|别忘")
CLAIM = re.compile("我.{0,5}(写|打|说|发)的|我答应|我保证|我没说过")
SWITCH = re.compile("切回公屏|翻看公屏|打开和.+的私聊")
RETRACTION = "刚才说的不算了"


def size(value):
    """Same JSON encoder as glory._generate. Counts Unicode characters, not tokens."""
    return len(json.dumps(value, ensure_ascii=False))


def visible(view):
    for row in glory._perceptions(view["actor"], view["events"]):
        yield {
            **row,
            "actor": GLORY_NAMES.get(row["actor"], ""),
            "target": GLORY_NAMES.get(row["target"], ""),
        }


def signature(row):
    return row["kind"], row["actor"], row["target"], row["text"]


def sample(events, me, before, *, links):
    """Select indices, then restore their original order. No state or private labels."""
    if len(events) <= 18 and size(events) <= size(before):
        return events
    budget = size(before)
    kept, used = set(), set()

    def take(*indices):
        nonlocal budget
        extra = set(indices) - kept
        cost = sum(size(events[i]) + 2 for i in extra)
        if len(kept) + len(extra) <= 18 and cost <= budget:
            kept.update(extra)
            used.update(signature(events[i]) for i in extra)
            budget -= cost

    # JSON array overhead for n>0 is exactly 2*n (brackets plus separators).
    take(*range(max(0, len(events) - 4), len(events)))
    threads = defaultdict(list)
    for i, row in enumerate(events):
        if row["kind"] in ("dm", "promise"):
            other = row["target"] if row["actor"] == me else row["actor"]
            threads[other].append(i)
    reverse = range(len(events) - 1, -1, -1)
    if links:
        # A withdrawal is something the actor read, never a change of game state.
        for thread in threads.values():
            promises = [i for i in thread if events[i]["kind"] == "promise"]
            if not promises:
                continue
            p = promises[-1]
            prior = [
                i for i in thread if i < p and events[i]["actor"] != events[p]["actor"]
            ]
            later = [
                i
                for i in thread
                if i > p
                and events[i]["actor"] == events[p]["actor"]
                and events[i]["text"] == RETRACTION
            ]
            take(p, *prior[-1:], *later[-1:])
        # Preserve the current protection for an explicit public claim.
        for i in reverse:
            row = events[i]
            if row["kind"] == "reply" and CLAIM.search(row["text"]):
                prompt = [
                    j for j in range(i) if events[j]["kind"] in ("question", "public")
                ]
                take(i, *prompt[-1:])
                break
        for kind in ("inspect", "gray"):
            for i in reverse:
                row = events[i]
                if row["kind"] == kind and not SWITCH.fullmatch(row["text"]):
                    take(i)
                    break
        # A visible request is a candidate for recall, never proof of acceptance.
        for thread in threads.values():
            last = max((i for i in thread if events[i]["actor"] == me), default=-1)
            pending = [i for i in thread if i > last]
            request = [i for i in pending if REQUEST.search(events[i]["text"])]
            for i in request[-1:] + pending[:1]:
                take(i)
    for thread in threads.values():
        take(thread[-1])
    for i in reverse:
        if len(kept) == 18:
            break
        if signature(events[i]) not in used:
            take(i)
    return [events[i] for i in sorted(kept)]


def variants(view):
    """Same actor, same actions and pending state. No monkeypatch of the IF runtime."""
    packet = glory.turn_input(view)
    source = list(visible(view))
    yield "live", packet
    for name in ("threads", "links"):
        selected = sample(source, packet["你"], packet[HISTORY], links=name == "links")
        candidate = {**packet, HISTORY: selected}
        assert len(selected) <= 18 and size(candidate) <= size(packet)
        assert selected[-4:] == source[-4:]
        yield name, candidate
