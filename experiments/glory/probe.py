"""Small synthetic model comparison. No real player data. See README for model cost."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from tempfile import TemporaryDirectory
from unittest.mock import patch

if __name__ == "__main__":
    _state = TemporaryDirectory(prefix="glory_probe_")
    os.environ["MOMO_STATE"] = _state.name

from mogents import dialogue, glory
from mogents.monet_contract import GloryGame, glory_view


def cases():
    g = GloryGame(3)
    g.player("awaken")
    g.emit("newcomer", "public", "这真是直播吗")
    yield "opening", glory_view(g, "momo")
    g.emit("cheese", "draft", "我先下楼")
    g.emit("", "gray", "先去拿青椒饼", "cheese")
    g.emit("cheese", "public", "刚刚那句也是你打的?")
    yield "private", glory_view(g, "momo")
    g.emit("cheese", "public", "它让我先去拿青椒饼，哪来的青椒饼啊?")
    yield "pasted", glory_view(g, "momo")

    g = GloryGame(2)
    g.player("awaken")
    g.emit("newcomer", "public", "我刚付过了，怎么没反应？")
    yield "unpaid", glory_view(g, "momo")
    g = GloryGame(2)
    g.player("awaken")
    g.emit("cheese", "public", "你也点一个试试?")
    g.emit("momo", "reply", "你想看我做什么呀")
    for _ in range(8):
        g.advance()
    yield "has_order", glory_view(g, "newcomer")
    g.commit("cheese", {"index": 0, "text": "能下楼了吧"})
    g.player("gray", "cheese", "别关网页", "protect")
    yield "gray", glory_view(g, "cheese")
    options = glory_view(g, "newcomer")["actions"]
    order = next(i for i, a in enumerate(options) if a["kind"] == "order")
    g.commit("newcomer", dict(index=order, text=""))
    g.player("spill")
    g.player("connect", "newcomer")
    for _ in range(19):
        g.advance()
    yield "investigate", glory_view(g, "newcomer")

    g = GloryGame(0)
    g.player("awaken")
    g.emit("27", "dm", "她刚才敲了两下。你那边呢", "cheese")
    g.emit("27", "dm", "她刚才敲了三下。你那边呢", "newcomer")
    g.read("newcomer", "27")
    g.read("newcomer", "public")
    g.read("cheese", "27")
    g.emit("cheese", "public", "你们也听到两下了?")
    yield "conflicting", glory_view(g, "newcomer")
    yield "bystander", glory_view(g, "xiaoman")
    g.emit("newcomer", "dm", "你那边几下", "27")
    g.read("27", "newcomer")
    yield "asked", glory_view(g, "27")
    g.emit("newcomer", "dm", "你帮我作个证行不行", "night")
    g.read("night", "newcomer")
    yield "quiet", glory_view(g, "night")


async def run(live, show_lines, focus=None):
    original = glory.turn_input

    def unguided(view):
        body = original(view)
        body.pop("还没做完")
        return body

    for label, inputs in [("free", unguided), ("agenda", original)]:
        with patch.object(glory, "turn_input", inputs):
            for name, view in cases():
                if focus and name not in focus:
                    continue
                text = json.dumps(inputs(view), ensure_ascii=False)
                if name in ("private", "bystander"):
                    assert ("青椒饼" if name == "private" else "三下") not in text
                if name == "pasted":
                    assert "青椒饼" in text
                if not live:
                    continue
                try:
                    choice = await glory.propose(view)
                except (RuntimeError, ValueError) as exc:
                    print(label, name, type(exc).__name__, flush=True)
                    continue
                line = choice["text"]
                action = view["actions"][choice["index"]]
                print(
                    label,
                    name,
                    action["kind"],
                    action["target"],
                    len(line),
                    line if show_lines else "",
                    flush=True,
                )
    if live:
        metrics = dialogue.client().history_metrics
        print(
            json.dumps(
                {
                    "requests": len(metrics),
                    "tokens": sum(
                        m.prompt_tokens + m.completion_tokens for m in metrics
                    ),
                    "latency_ms": [m.latency_ms for m in metrics],
                }
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live",
        action="store_true",
        help="run 22 synthetic turns against configured model",
    )
    parser.add_argument(
        "--show-synthetic",
        action="store_true",
        help="inspect model replies for these fixtures only",
    )
    parser.add_argument("--focus", nargs="+", choices=[name for name, _ in cases()])
    args = parser.parse_args()
    asyncio.run(run(args.live, args.show_synthetic, args.focus))
