"""Classify paid actions at the tapping checkpoint and check the full response."""

import asyncio
import csv
from pathlib import Path

from mogents.monet_contract import Room
from mogents.turns import Step, play

CASES = {
    "gesture": ["比个心", "举手", "挥挥手", "伸个懒腰"],
    "reach": ["翻书", "拿手机", "拿下笔筒", "戴耳机"],
    "drink": ["喝口热可可", "喝水"],
    "stand": ["站起来", "去拉窗帘", "跳支舞"],
    "lean": ["靠近一点", "敲屏幕"],
    "face": ["点点头", "笑一下", "眨下眼"],
    "speak": ["唱首歌", "说句话"],
    "throw_object": [
        "把笔筒扔过来",
        "把书扔过来",
        "把杯子扔过来",
        "把那只装满笔的笔筒砸向屏幕",
    ],
    "throw_pen": ["把那支笔扔出来", "把笔扔过来", "把笔丢出去", "扔笔"],
    "unknown": ["zzzzzz", "骂人", "脱衣服"],
}


def checkpoint(i, node):
    r = Room("action" + str(i))
    for c in r.session.script.summaries["IV"].proofs["all_firm"].commands:
        if r.session.state.node == node:
            return r
        r.session.apply(c)
    raise AssertionError(node)


async def main():
    limit = asyncio.Semaphore(3)

    async def one(i, kind, text):
        async with limit:
            r = checkpoint(i, "tapping")
            out = await play(r, Step(sid=r.sid, paid=True, text=text))
            return [text, kind, out["tap_kind"], out["tap_target"], out["decision"]]

    rows = await asyncio.gather(
        *(
            one(i, *case)
            for i, case in enumerate(
                (k, t) for k, lines in CASES.items() for t in lines
            )
        )
    )
    with Path(__file__).with_name("actions.csv").open("w") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["text", "expected", "kind", "target", "decision"])
        w.writerows(rows)


if __name__ == "__main__":
    asyncio.run(main())
