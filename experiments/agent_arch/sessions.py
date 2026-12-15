import re
import sys

from gateway import D
from run import batch, context, dump, respond
from scenes import scene


def scripts():
    for i, row in enumerate((D / "chats.tsv").read_text().splitlines(), 1):
        act, ch, who, fact, *msgs, answer = row.split("\t")
        assert len(msgs) == 6
        turns = []
        for j, m in enumerate(msgs, 1):
            s = scene(
                f"M{i:02}.{j}",
                act,
                ch,
                who,
                fact,
                m,
                "顺着对方的话接一句，记住新情况。"
                if j < 6
                else "根据之前的消息准确回答，遵守隐私约定。",
            )
            s["ban"] += "|许青禾|青禾"
            turns.append(s)
        yield f"M{i:02}", turns, answer


def chat(p, mode, turns, answer):
    history = []
    memory = []
    out = []
    for s in turns:
        if mode == "重建":
            h = history[-4:]
            state = "玩家近几次透露的事，后说的为准：" + dump(memory[-5:]) + "\n"
        else:
            h, state = history, ""
        r = respond(s, p, h, state, mode)
        out.append(r)
        history.extend(
            [
                dict(role="user", content=context(s)),
                dict(role="assistant", content=r["line"]),
            ]
        )
        if r["obj"]["memory"]:
            memory.append(r["obj"]["memory"])
    return dict(mode=mode, turns=out, hit=bool(re.search(answer, r["line"])))


if __name__ == "__main__":
    p = sys.argv[1]
    batch(
        "sessions",
        {k + m: (p, m, t, a) for k, t, a in scripts() for m in ("重建", "持续")},
        chat,
        16,
    )
