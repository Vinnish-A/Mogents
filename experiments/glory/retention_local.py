"""Read-only observations on locally scheduled IF turns, without injecting chat."""

import asyncio
import os
from collections import Counter, defaultdict
from tempfile import TemporaryDirectory
from unittest.mock import patch

if __name__ == "__main__":
    _tmp = TemporaryDirectory(prefix="glory_retention_local_")
    os.environ["MOMO_STATE"] = _tmp.name

from mogents import glory
from .bench import play
from .retention import HISTORY, signature, size, variants, visible


def observe(view, results):
    source = list(visible(view))
    last = {}
    promises = set()
    for name, packet in variants(view):
        me = packet["你"]
        if name == "live":
            for e in source:
                if e["kind"] in ("dm", "promise"):
                    peer = e["actor"] if e["target"] == me else e["target"]
                    last[peer] = e
                    if e["kind"] == "promise":
                        promises.add(signature(e))
        pending = {
            signature(e)
            for e in last.values()
            if e["actor"] != me and e["kind"] == "dm"
        }
        row = results[name]
        selected = packet[HISTORY]
        keys = {signature(e) for e in selected}
        row["turns"] += 1
        row["long"] += len(source) > 18
        row["chars"] += size(packet)
        row["latest_dm"] += len(pending)
        row["in_window"] += len(pending & keys)
        row["pledges"] += len(promises)
        row["pledges_seen"] += len(promises & keys)
        row["tail_count"] += min(len(source), 8)
        row["tail_kept"] += sum(signature(e) in keys for e in source[-8:])


async def run():
    propose = glory.propose
    results = defaultdict(Counter)

    async def observed(view, *, mode):
        assert mode == "local"
        observe(view, results)
        return await propose(view, mode=mode)

    with patch.object(glory, "propose", observed):
        for intervention in (False, True):
            for seed in range(24):
                await play(seed, glory.choose_actor, intervention, mode="local")
    for arm, row in results.items():
        row["mean_chars"] = round(row.pop("chars") / row["turns"])
        print(arm, dict(row))


if __name__ == "__main__":
    asyncio.run(run())
