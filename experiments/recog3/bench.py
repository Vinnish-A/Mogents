"""Full-turn replay on isolated legal story checkpoints. No network mocks."""

import asyncio
import copy
import csv
import random
import sys
import time
from pathlib import Path

from mogents import turns
from mogents.monet_contract import Room

D = Path(__file__).parent


def setup(g):
    r = Room("test" + g)
    s = r.session
    for c in s.script.summaries["IV"].proofs["all_firm"].commands:
        if (
            g == "greet"
            or g == "pact"
            and c.get("name") == "bind_27"
            or g == "honest"
            and s.state.node == "screenshot"
            or g == "remember"
            and c.get("event", {}).get("type") == "remember_芝士焗饭"
        ):
            break
        s.apply(c)
    if g in ("stay", "signal"):
        for name in ["clear", "deny", "deny", "memory"] + (
            ["refuse", "kick", "return", "spill"] if g == "signal" else []
        ):
            s.apply(
                dict(op="return", elapsed=0)
                if name == "return"
                else dict(op="action_settled" if s.state.active else "choice", name=name)
            )
        if g == "signal":
            r.signals = {"27": "救我"}
    assert (
        s.state.node
        == dict(
            stay="stay1",
            signal="pen",
            greet="welcome",
            honest="screenshot",
            pact="negotiate",
            remember="negotiate",
        )[g]
    )
    return r


async def main(label):
    cases = list(csv.reader((D / "cases.tsv").open(), delimiter="\t"))
    bases = {g: setup(g) for g, _, _ in cases}
    limit = asyncio.Semaphore(6)

    async def one(i):
        async with limit:
            g, want, line = cases[i]
            base = bases[g]
            r = copy.copy(base)
            r.session = copy.deepcopy(
                r.session, {id(base.session.script): base.session.script}
            )
            r.signals = base.signals.copy()
            r.pending = {}
            r.followups = []
            r.memory = {}
            r.replies = {}
            r.called = []
            r.reset_clock()
            channel = {
                "honest": "dm:27",
                "remember": "dm:芝士焗饭",
                "pact": "dm:27",
            }.get(g, "public")
            start = time.perf_counter()
            result = await turns.play(
                r, turns.Step(sid=r.sid, text=line, channel=channel)
            )
            ms = round(1000 * (time.perf_counter() - start))
            s = r.session.state
            got = {
                "stay": {"kick": "refuse", "stay2": "evade", "diary": "accept"}.get(
                    s.node, "-"
                ),
                "pact": r.signals.get("27", "-"),
                "signal": "signal" if "27" in r.called else "-",
                "greet": s.node if s.node in ("exam", "finals", "visiting") else "-",
                "honest": "honest" if s.values["truth"] else "-",
                "remember": "remember_芝士焗饭"
                if s.counts.get("remember_芝士焗饭")
                else "-",
            }[g]
            return [
                i + 1,
                g,
                want,
                got,
                result["decision"],
                ms,
                int(result.get("fallback", False)),
            ]

    ids = list(range(len(cases)))
    random.Random(42).shuffle(ids)
    rows = sorted(await asyncio.gather(*(one(i) for i in ids)))
    with (D / (label + ".csv")).open("w") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["id", "group", "expected", "actual", "decision", "ms", "fallback"])
        w.writerows(rows)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
