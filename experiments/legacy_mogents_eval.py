"""Replay ba9c255, pinned alongside Monet c059e58 by Momo baa9502.

The default manager path uses the historical auto router. The separate judge file
measures just SemanticJudge for the same non-nickname messages. Run this script
in its own Python process so no current model code is imported first.
"""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import traceback

from live_eval import ROOT, HERE, archive, cases


def context(row):
    for item in row.get("context", ()):
        if isinstance(item, dict):
            yield item["speaker"], item["text"]
        else:
            actor, colon, text = item.partition(": ")
            yield (actor, text) if colon else ("", item)


def play(manager, entry, row, direct):
    from mogents.bridge import MomoProtocolAdapter
    text = row["input"]
    if row.get("track") == "nickname":
        out = manager.review_nickname(sid=entry.sid, nickname=text)
        return dict(pred=out["verdict"], category=out["category"], route=out["via"])
    act = row.get("stage", 2)
    bb = entry.harness.blackboard
    for speaker, msg in context(row):
        bb.append_event(channel="public", actor=speaker, text=msg)
    if direct:
        MomoProtocolAdapter.sync_blackboard_from_context(bb, stage=act)
        result, metrics, probe = entry.harness.judge.evaluate_with_signal(text, bb, channel="public")
        u = result.model_dump()
        bb.append_event(channel="public", actor="玩家", text=text)
        abuse = u["meme_usage"] == "hostile_abuse" or ("troll_harass" in u["speech_acts"] and u["sincerity"] == 0)
        meme = u["meme_usage"] in ("horror_shield", "disruptive_meme")
        route = "semantic_judge"
        ms = metrics.latency_ms
        radar = probe is not None
    else:
        out = manager.run_turn(sid=entry.sid, player_text=text, stage=act)
        if not out["ok"]:
            return {"error": out["why"]}
        detail = out.get("mogents", {})
        u = detail.get("utterance", {})
        abuse = bool(out.get("insult") or out.get("harass") == "clear")
        meme = bool(out.get("meme") or out.get("mutations", {}).get("mockery") == "COUNTERED")
        route = detail.get("matched_bucket") or out.get("decision") or out.get("intent") or "prepass"
        ms = out.get("ms")
        radar = any(item.startswith("live_radar:") for item in detail.get("state_deltas", []))
    return dict(pred="hostile_abuse" if abuse else "deconstruct_meme" if meme else "normal_chat",
                usage=u.get("meme_usage"), acts=u.get("speech_acts"), route=route,
                radar=radar, ms=ms)


def run_group(manager, rows, direct):
    entry = manager.create_session()
    for row in rows:
        try:
            result = play(manager, entry, row, direct)
        except Exception as exc:
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            result = {"error": type(exc).__name__, "location": f"{Path(frame.filename).name}:{frame.lineno}"}
        yield {"id": row["id"], **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", default=10, type=int)
    parser.add_argument("--retry-errors", action="store_true")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory(prefix="mogents-ba9c255-") as tmp:
        root = Path(tmp)
        os.environ["MOMO_STATE"] = str(root / "state")
        os.environ.setdefault("MOMO_SECRETS_PATH", str(ROOT / "config/secrets.toml"))
        archive(HERE.parent, "ba9c255", root / "Mogents", "mogents")
        archive(ROOT / "Monet", "c059e58", root / "Monet", "monet")
        sys.path[:0] = [str(root / "Mogents"), str(root / "Monet")]
        from mogents.bridge import MogentsSessionManager
        from mogents import bridge
        import monet
        assert Path(bridge.__file__).is_relative_to(root) and Path(monet.__file__).is_relative_to(root)
        groups = defaultdict(list)
        for row in cases():
            groups[row.get("session", row["id"])].append(row)
        dest = HERE / "results"
        dest.mkdir(exist_ok=True)
        results = {}
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            jobs = {}
            for direct, tag in [(False, "ba9c255"), (True, "ba9c255_judge")]:
                manager = MogentsSessionManager(enable_live_probe=True)
                path = dest / f"{tag}.jsonl"
                existing = {}
                if args.retry_errors and path.exists():
                    existing = {r["id"]: r for r in map(json.loads, path.read_text().splitlines())}
                results[path] = existing
                for rows in groups.values():
                    if direct and rows[0].get("track") == "nickname":
                        continue
                    if all(r["id"] in existing and "error" not in existing[r["id"]] for r in rows):
                        continue
                    jobs[pool.submit(list, run_group(manager, rows, direct))] = path
            for job in as_completed(jobs):
                path = jobs[job]
                current = results[path]
                for r in job.result():
                    previous = current.get(r["id"], {})
                    if "error" in previous:
                        r["initial_error"] = previous["error"]
                    current[r["id"]] = r
                pending = path.with_suffix(".tmp")
                pending.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in current.values()))
                pending.replace(path)
        for path, rows in results.items():
            print(path.name, len(rows), "errors", sum("error" in r for r in rows.values()))


if __name__ == "__main__":
    main()
