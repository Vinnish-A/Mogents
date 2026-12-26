"""Compare up to four personal decisions on three synthetic histories. Never log model text."""

import argparse
import asyncio
import os
from tempfile import TemporaryDirectory


async def run(mode):
    from .resumption import sample
    from .proof import NEW, play, offer, questions, verify, eligible
    from mogents import glory
    from mogents.monet_contract import glory_view

    for actor in ("27", "cheese", "night", "xiaoman"):
        for arm in ("claim", "unopened", "verified"):
            g = sample(2)
            g.read(actor, NEW)
            play(g, NEW, "inspect", archive=True)
            play(g, NEW, "question", unlock=412)
            play(g, NEW, "inspect", replay=412)
            g.emit(NEW, "dm", "笔掉到我这边了。", actor)
            if arm != "claim":
                questions(g)
            if arm == "verified":
                verify(g, actor)
            offer(g, actor)
            assert eligible(g, actor) == (arm == "verified")
            start = g.tick
            decisions = []
            for _ in range(4):
                view = glory_view(g, actor)
                pick = await glory.propose(view, mode=mode)
                choice = view["actions"][pick["index"]]
                decisions.append("decline" if choice.get("decline") else choice["kind"])
                g.schedule(actor, pick)
                while actor in g.writing:
                    g.advance()
                assert arm == "verified" or "promise" not in g.facts[actor]
                if "answered" in g.facts[actor]:
                    break
                g.advance()
            print(actor, arm, decisions, g.tick - start, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        os.environ["MOMO_STATE"] = tmp
        asyncio.run(run("model" if args.live else "local"))
