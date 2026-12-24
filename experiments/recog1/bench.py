"""Run synthetic player inputs in independent Monet sessions. Use a temporary state."""

import asyncio
import copy
import csv
import random
import sys
import time
from pathlib import Path

from mogents.monet_contract import Room
from mogents.turns import Step, play

D = Path(__file__).parent


def prepare(group):
    r = Room("sample" + group)
    s = r.session
    node = dict(
        public="welcome",
        box="archive",
        proof="negotiate",
        stay="clear",
        signal="clear",
        pact="negotiate",
    )[group]
    path = "alone" if group in ("box", "stay") else "all_firm"
    for cmd in s.script.summaries["IV"].proofs[path].commands:
        if group == "pact":
            if cmd.get("name") == "bind_27":
                break
        elif s.state.node == node:
            break
        s.apply(cmd)
    if group in ("stay", "signal"):
        for name in ["clear", "deny", "deny", "memory"] + (
            ["refuse", "kick", "return", "spill"] if group == "signal" else []
        ):
            s.apply(
                dict(op="return", elapsed=0)
                if name == "return"
                else dict(op="action_settled" if s.state.active else "choice", name=name)
            )
        if group == "signal":
            r.signals = {"27": "今天雨好大", "小满": "救我"}
    if group == "pact":
        assert "bind_27" in s.stage()["choices"]
    else:
        assert s.state.node == dict(stay="stay1", signal="pen").get(group, node), (
            s.state.node
        )
    return r


async def main(label, source="cases.tsv"):
    cases = list(csv.reader((D / source).open(), delimiter="\t"))
    base = {g: prepare(g) for g, _, _ in cases}
    limit = asyncio.Semaphore(6)

    async def test(i):
        g, expected, text = cases[i]
        async with limit:
            r = copy.copy(base[g])
            r.session = copy.deepcopy(
                r.session, {id(r.session.script): r.session.script}
            )
            r.signals = r.signals.copy()
            r.replies = {}
            r.memory = {}
            r.called = []
            s = r.session
            req = Step(
                sid=r.sid,
                channel=dict(box="qbox", proof="qbox", pact="dm:27").get(g, "public"),
                text=text,
            )
            start = time.perf_counter()
            res = await play(r, req)
            ms = round(1000 * (time.perf_counter() - start))
            dec = res["decision"]
            actual = dict(
                stay={"kick": "refuse", "diary": "accept", "stay2": "evade"}.get(
                    s.state.node, "-"
                ),
                pact=r.signals.get("27", "-"),
                signal="signal" if s.state.node == "called" else "-",
                public=dec if dec in ("offence", "meme") else "-",
                box=dec if dec.startswith("ask_") else "-",
                proof=next(iter(s.state.qa), "-"),
            )[g]
            return i + 1, g, expected, actual, ms, int(res.get("fallback", False))

    order = list(range(len(cases)))
    random.Random(27).shuffle(order)
    rows = sorted(await asyncio.gather(*(test(i) for i in order)))
    with (D / (label + ".csv")).open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["id", "group", "expected", "actual", "ms", "fallback"])
        writer.writerows(rows)


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
