"""Counterfactual tests on local selection, never installed in the live director."""

import asyncio
from collections import Counter
from dataclasses import dataclass, replace
import json
from .audit import room, tick
from mogents import glory
from mogents.monet_contract import GLORY_CAST, glory_view, GloryGame


async def ablate(n):
    """Hold actual opportunities and event history fixed. Remove narrative fields."""
    samples = changes = 0
    per_actor = Counter()
    for seed in range(n):
        game = room(seed)
        for _ in range(110):
            if game.node in {"F1", "G6"}:
                break
            for a in GLORY_CAST:
                v = glory_view(game, a)
                if len(v["actions"]) < 2:
                    continue
                without = dict(v, profile="", goal="", memory=[], pending=[])
                changes += await glory.propose(v, mode="local") != await glory.propose(
                    without, mode="local"
                )
                samples += 1
                per_actor[a] += 1
            await tick(game)
    return samples, changes, per_actor


@dataclass(frozen=True)
class Plan:
    kind: str
    target: str
    # Number of this actor's available turns since the unfinished action.
    missed: int = 0
    draft: str = ""

    def matches(self, a):
        return (a["kind"], a["target"]) == (self.kind, self.target) and not a.get(
            "fixed"
        )


def choose(v, plan, policy):
    """A private intention can re-rank an existing reversible action, never add one."""
    if not plan or policy == "current":
        return glory._local(v)
    actions = v["actions"]
    bonus = 20 if policy == "rigid" else min(5, 2 + plan.missed)
    weighted = [
        dict(a, priority=a.get("priority", 0) + bonus) if plan.matches(a) else a
        for a in actions
    ]
    pick = glory._local(dict(v, actions=weighted))
    a = actions[pick["index"]]
    if policy == "bookmark" and plan.matches(a) and plan.draft in a.get("variants", ()):
        # Only applied to the exact controlled no-news branches below. Never
        # carry a line across a changed recipient, new testimony or a refusal.
        pick["text"] = plan.draft
    return pick


def sample(seed):
    g = room(seed)
    for _ in range(8):
        g.advance()
    actions = glory_view(g, "newcomer")["actions"]
    i = next(i for i, a in enumerate(actions) if a["kind"] == "order")
    g.commit("newcomer", dict(index=i, text=actions[i]["text"]))
    g.player("connect", "newcomer")
    g.player("spill")
    g.read("27", "newcomer")
    return g


def scene(seed, policy, condition):
    # Supplied private intention for 27: compare notes with Cheese. It was NOT
    # inferred from free text. A reply is a completed contact, not a verified clue.
    g = sample(seed)
    plan = Plan("dm", "cheese")
    if condition == "absent":
        g.depart("cheese")
        g.player("relogin", "cheese")
    if condition == "claim":
        g.read("27", "public")
        g.emit("momo", "reply", "27，那行灰字是我写的呀。")
    if condition == "cursor":
        g.player("offset", "27")
        g.player("gray", "27", "在吗", "other")
    if condition == "burst":
        for _ in range(20):
            g.emit("newcomer", "dm", "在吗", "27")
    # Same number of choices in each branch. Read the received DM even when
    # another window had focus. No game clock advances for the other five actors.
    result = []
    for turn in range(4):
        g.advance()
        if condition == "repeat":
            g.read("27", "newcomer")
            g.emit("newcomer", "dm", "在吗", "27")
        g = GloryGame.restore(json.loads(json.dumps(g.save())))
        v = glory_view(g, "27")
        pick = choose(v, plan, policy)
        action = v["actions"][pick["index"]]
        g.commit("27", pick)
        result.append((action["kind"], action["target"]))
        if plan.matches(action):
            break
        plan = replace(plan, missed=plan.missed + 1)
    return result


def experiment(n):
    report = []
    for condition in ("quiet", "burst", "repeat", "cursor", "claim", "absent"):
        for policy in ("current", "soft", "rigid"):
            runs = [scene(seed, policy, condition) for seed in range(n)]
            total = sum(("dm", "cheese") in seq for seq in runs)
            first = sum(seq[0] == ("dm", "cheese") for seq in runs)
            distracted = sum(seq[0] == ("dm", "newcomer") for seq in runs)
            challenge = sum(seq[0][0] == "question" for seq in runs)
            handled = sum(seq[0][0] in ("accept", "reject", "edit") for seq in runs)
            if condition == "absent":
                assert total == 0
            if condition == "cursor":
                assert handled == n
            report.append(
                (condition, policy, first, total, distracted, challenge, handled)
            )
    return report


def self_selected(n=120, peer=False):
    """Replay only plans the local policy already selected before the interruption."""
    print("peer", peer)
    counts = Counter()
    for seed in range(n):
        for actor in ("cheese", "27", "xiaoman", "night"):
            g = sample(seed)
            if peer:
                sender = "27" if actor != "27" else "cheese"
                g.read(actor, sender)
                g.emit(sender, "dm", "你那边也听到敲门声了吗？", actor)
            # Advance through up to four earlier personal actions to expose a range
            # of ordinary conversations. The intention is sampled before delivery.
            for turn in range(5):
                g.advance()
                v = glory_view(g, actor)
                pick = glory._local(v)
                chosen = v["actions"][pick["index"]]
                if (
                    chosen["kind"] == "dm"
                    and chosen["target"] != "newcomer"
                    and not chosen.get("fixed")
                ):
                    break
                g.commit(actor, pick)
            else:
                continue
            counts[actor, "eligible"] += 1
            before = json.dumps(g.save())
            for policy in ("current", "soft", "bookmark", "rigid"):
                for condition in ("quiet", "repeat", "gray"):
                    replay = GloryGame.restore(json.loads(before))
                    plan = Plan(chosen["kind"], chosen["target"], draft=pick["text"])
                    if condition == "gray":
                        replay.player("offset", actor)
                        replay.player("gray", actor, "在吗", "other")
                    for turn in range(4):
                        if condition == "repeat":
                            replay.read(actor, "newcomer")
                            replay.emit("newcomer", "dm", "在吗", actor)
                        view = glory_view(replay, actor)
                        proposed = choose(view, plan, policy)
                        a = view["actions"][proposed["index"]]
                        replay.commit(actor, proposed)
                        if plan.matches(a):
                            counts[actor, policy, condition] += 1
                            if proposed["text"] == pick["text"]:
                                counts[actor, policy, condition, "same"] += 1
                            break
                        replay.advance()
                        plan = replace(plan, missed=plan.missed + 1)
    for actor in ("cheese", "27", "xiaoman", "night"):
        for policy in ("current", "soft", "bookmark", "rigid"):
            print(
                actor,
                policy,
                counts[actor, "eligible"],
                *(
                    f"{counts[actor, policy, k]}/{counts[actor, policy, k, 'same']}"
                    for k in ("quiet", "repeat", "gray")
                ),
            )


if __name__ == "__main__":
    count = 120
    samples, changes, actors = asyncio.run(ablate(count))
    print("ablation", samples, changes, dict(actors))
    for row in experiment(count):
        print(*row)
    self_selected()
    self_selected(peer=True)
