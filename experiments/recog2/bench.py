"""Replay a single out-of-order message, then advance with actual Monet commands."""

import asyncio, csv, sys, time
from pathlib import Path
from mogents.monet_contract import Room
from mogents.turns import Step, play

D = Path(__file__).parent
cases = list(csv.reader((D / "cases.tsv").open(), delimiter="\t"))


def setup(i, node, goal):
    r = Room(f"timing{i}")
    s = r.session
    if "question" not in s.script.beats and node in ("question", "replays"):
        node = "negotiate"
    commands = s.script.summaries["IV"].proofs["all_firm"].commands
    for cmd in commands:
        if s.state.node == node:
            break
        if cmd.get("name") == "honest" and goal == "truth":
            r.apply(dict(op="timeout", elapsed=60))
        elif cmd.get("name") == "believed" and goal == "truth":
            continue
        elif s.state.node == "archive" and goal == "saw_shadow":
            r.apply(
                next(c for c in commands if c.get("event", {}).get("type") == "ask_868")
            )
            r.apply(dict(op="choice", name="pause"))
            if node == "shadow":
                break
            r.apply(dict(op="action_settled", name="shadow"))
            r.apply(dict(op="timeout", elapsed=60))
        else:
            r.apply(cmd)
    assert s.state.node == node, (node, s.state.node)
    if node == "negotiate" and not s.state.values["v412"]:
        for c in commands:
            if c.get("event", {}).get("type") in (
                "dark_done",
                "ask_868",
                "ask_412",
                "ask_655",
                "ask_hidden_late",
            ):
                r.apply(c)
    if s.stage()["act"] in ("II", "III") and goal not in ("truth", "saw_shadow"):
        day = "412" if "412" in goal or "orange" in goal else "868"
        r.apply(
            next(c for c in commands if c.get("event", {}).get("type") == "ask_" + day)
        )
    return r


def advance(r, actor, goal):
    s = r.session
    cmds = s.script.summaries["IV"].proofs["all_firm"].commands
    if goal == "truth":
        if s.state.node in ("welcome", "visitor", "desync", "compare"):
            start = (
                next(i for i, c in enumerate(cmds) if c.get("name") == s.state.node)
                if s.state.node != "welcome"
                else 0
            )
            for cmd in cmds[start:]:
                if s.state.node == "screenshot" or s.state.values["truth"]:
                    break
                r.apply(cmd)
        return s.state.values["truth"] == 1
    if goal == "saw_shadow":
        if s.state.node == "shadow":
            r.apply(dict(op="action_settled", name="shadow"))
        return s.state.values["saw_shadow"] == 1
    if s.stage()["act"] in ("II", "III"):
        for cmd in cmds:
            if s.state.node == "empty":
                break
            if cmd.get("name") == s.state.node and s.state.active:
                r.apply(cmd)
            elif s.state.node == "archive" and cmd.get("name") == "continue":
                r.apply(cmd)
            elif (
                s.state.node == "tapping"
                and cmd.get("op") == "choice"
                and cmd.get("name") == "drink"
            ):
                r.apply(cmd)
    if goal == "bind" or goal in ("next_夜航", "together_小满"):
        if s.state.node == "replays":
            for c in cmds:
                if c.get("event", {}).get("type") in (
                    "dark_done",
                    "ask_868",
                    "ask_412",
                    "ask_655",
                    "ask_hidden_late",
                ):
                    r.apply(c)
            r.apply(dict(op="choice", name="done"))
        if s.state.node == "question":
            r.apply(dict(op="choice", name="done"))
        if not s.state.values["v412"]:
            for c in cmds:
                if c.get("event", {}).get("type") in (
                    "dark_done",
                    "ask_868",
                    "ask_412",
                    "ask_655",
                    "ask_hidden_late",
                ):
                    r.apply(c)
        for c in cmds:
            if c["op"] == "display":
                r.apply(c)
            if c.get("event", {}).get("source") == "dm:" + actor:
                if (
                    c["event"]["type"] == goal
                    or actor in s.state.bound
                    or s.state.counts.get(goal)
                ):
                    break
                r.apply(c)
        if goal == "bind":
            return actor in s.state.bound and actor in r.signals
    return bool(s.state.counts.get(goal))


async def run(i):
    when, node, actor, goal, text = cases[i]
    r = setup(i, node, goal)
    start = time.perf_counter()
    result = await play(r, Step(sid=r.sid, channel="dm:" + actor, text=text))
    ms = round((time.perf_counter() - start) * 1000)
    ok = advance(r, actor, goal)
    return [
        i + 1,
        when,
        node,
        goal,
        result["decision"],
        int(ok),
        ms,
        int(result.get("fallback", False)),
        " ".join(result["reply"]),
    ]


async def main(label):
    limit = asyncio.Semaphore(4)

    async def one(i):
        async with limit:
            return await run(i)

    rows = await asyncio.gather(*(one(i) for i in range(len(cases))))
    with (D / (label + ".csv")).open("w") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            ["id", "when", "node", "goal", "decision", "ok", "ms", "fallback", "reply"]
        )
        w.writerows(rows)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
