"""Two choices for each actor on isolated inputs. Logs counts, never notes or dialogue."""

import argparse
import asyncio
import json
import os
from tempfile import TemporaryDirectory
from collections import Counter


async def run():
    from .resumption import sample
    from mogents import glory
    from mogents.monet_contract import GLORY_CAST, GloryGame, glory_view

    stats = Counter()
    for actor in GLORY_CAST:
        g = sample(6)
        saved = {}
        for turn in range(2):
            g.read(actor, "public")
            g.emit(
                "cheese" if actor != "cheese" else "27",
                "public",
                "你们那儿是不是也少了支笔？" if not turn else "我重看了一遍，没少。",
            )
            view = glory_view(g, actor)
            if turn:
                assert glory.turn_input(view)["私人草稿"] == saved
                stats["received_previous"] += bool(saved)
            pick = await glory.propose(view, mode="model")
            g.schedule(actor, pick)
            before = saved
            saved = glory_view(g, actor)["notes"]
            stats["changed"] += bool(turn and before != saved)
            stats["named_belief"] += bool(set(saved.get("判断", {})) - {"局面"})
            stats["decisions"] += 1
            stats["edits"] += bool(pick.get("notes"))
            stats["updated"] += bool(turn and pick.get("notes"))
            stats["with_references"] += bool(saved.get("判断"))
            assert "notes" not in g.screen()
            assert all(
                not glory_view(g, peer)["notes"] for peer in GLORY_CAST if peer != actor
            )
            g = GloryGame.restore(json.loads(json.dumps(g.save())))
            assert glory_view(g, actor)["notes"] == saved
            while actor in g.writing:
                g.advance()
    print(dict(stats))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.parse_args()
    with TemporaryDirectory() as tmp:
        os.environ["MOMO_STATE"] = tmp
        asyncio.run(run())
