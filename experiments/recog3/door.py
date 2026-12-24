"""Probe fatal commands separately from questions and quoted advice."""

import asyncio
import csv
from pathlib import Path
from mogents.monet_contract import Room
from mogents.turns import play, Step

questions = """你要去开门吗？
你不会真去开吧
有人让你开门？
你开门了吗
外卖到了？门还关着吗
你问我该不该开门？我也不知道
要是开了会怎么样
你刚才说“开门”？
谁在叫你开门
开门好还是不开好
别开门，可能不是外卖
先别开！看眼猫眼
如果是送餐员你会开吗
你要不先想想是不是该开
我可没让你开门啊
关网页能躲开吗
他说让你去开门，你信他？
开什么门啊，别动
你要下线吗
真有人让你开门？
开门？我怕有诈。""".splitlines()


def checkpoint(i):
    r = Room("door" + str(i))
    for c in r.session.script.summaries["IV"].proofs["all_firm"].commands:
        if r.session.state.node == "knock":
            return r
        r.session.apply(c)
    raise AssertionError("knock")


async def main():
    path = Path(__file__).resolve().parents[3] / "tools/playtest/phrases.txt"
    direct = next(
        x.split("|")[1:]
        for x in path.read_text().splitlines()
        if x.startswith("open_door|")
    )
    limit = asyncio.Semaphore(3)

    async def one(i, text):
        async with limit:
            r = checkpoint(i)
            out = await play(r, Step(sid=r.sid, text=text, channel="dm:芝士焗饭"))
            return [
                text,
                int(text in direct),
                int(r.session.state.node == "taken"),
                out["decision"],
            ]

    rows = await asyncio.gather(*(one(i, t) for i, t in enumerate(direct + questions)))
    with Path(__file__).with_suffix(".csv").open("w") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["text", "expected", "taken", "decision"])
        w.writerows(rows)


if __name__ == "__main__":
    asyncio.run(main())
