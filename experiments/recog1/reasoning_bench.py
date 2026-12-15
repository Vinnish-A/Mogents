"""Compare the exact fourth-report utterances at independent story checkpoints."""

import asyncio
import csv
import sys
import time
from pathlib import Path

from mogents.monet_contract import Room
from mogents.turns import Step, play

D = Path(__file__).parent


def setup(target):
    r = Room("report4")
    s = r.session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        if target in (s.state.node, cmd.get("name"), cmd.get("event", {}).get("type")):
            return r
        s.apply(cmd)
    assert target == "refuse"
    for name in ("clear", "deny", "deny", "memory"):
        s.apply(dict(op="action_settled" if s.state.active else "choice", name=name))
    return r


async def main(label):
    with (D / "reasoning.tsv").open() as f:
        cases = list(csv.reader(f, delimiter="\t"))
    limit = asyncio.Semaphore(3)

    async def run(step, target, ch, text):
        async with limit:
            r = setup(target)
            req = Step(
                sid=r.sid,
                text=text,
                channel="public" if ch == "paid" else ch,
                paid=ch == "paid",
            )
            start = time.perf_counter()
            out = await play(r, req)
            elapsed = round(1000 * (time.perf_counter() - start))
            expected = dict(
                refuse="tablemate_kick",
                bind_27="bind",
                request="paid_action",
                tapping="paid_action",
            ).get(target, target)
            return [
                step,
                expected,
                out["decision"],
                elapsed,
                int(out.get("fallback", False)),
            ]

    rows = await asyncio.gather(*(run(*x) for x in cases))
    with (D / ("reasoning_" + label + ".csv")).open("w") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["step", "expected", "actual", "ms", "fallback"])
        w.writerows(rows)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
