"""Forward the displayed answer, never a hand-crafted record."""

import asyncio
import csv
import sys
import time

from bench import D, prepare

from mogents.turns import Step, play


async def main(label):
    cases = list(csv.reader((D / "cases.tsv").open(), delimiter="\t"))
    limit = asyncio.Semaphore(5)

    async def test(i, key, q):
        async with limit:
            r = prepare("proof")
            s = r.session
            actor = {"alone": "夜航", "calendar": "小满", "missing": "小满"}.get(
                key, "27"
            )
            score = s.script.actors[actor].score
            response = await play(r, Step(sid=r.sid, channel="qbox", text=q))
            old = s.state.values[score]
            req = Step(
                sid=r.sid,
                channel="dm:" + actor,
                text="转发提问箱",
                forwarded_qbox=dict(q=q, a=response["reply"][0]),
            )
            start = time.perf_counter()
            f = await play(r, req)
            elapsed = round((time.perf_counter() - start) * 1000)
            delta = s.state.values[score] - old
            expected = key + "_" + actor if key != "-" else "irrelevant"
            return (
                i + 1,
                expected,
                f["decision"],
                delta,
                elapsed,
                int(f.get("fallback", False)),
            )

    rows = await asyncio.gather(
        *(test(i, k, q) for i, (g, k, q) in enumerate(cases) if g == "proof")
    )
    with (D / ("forward_" + label + ".csv")).open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["id", "expected", "actual", "delta", "ms", "fallback"])
        writer.writerows(rows)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
