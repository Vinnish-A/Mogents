"""Use the HTTP playtest client to compare complete, ordered fourth-act results."""

import argparse, contextlib, sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools/playtest"))
import play
import httpx


def routes():
    lines = (play.HERE / "routes/all_firm.txt").read_text().splitlines()
    start = lines.index("小游戏 赢")
    q = lines.index("提问 那支旧笔原来是谁的？")
    dm = lines.index("转发 27 5")
    end = lines.index("下一段 确认")
    proposals = [x for x in lines[dm:end] if "我在公屏发救我" in x]
    evidence = [x for x in lines[dm:end] if x not in proposals]
    assert len(proposals) == 4
    yield "first", lines[:start] + proposals + lines[start:dm] + evidence + lines[end:]
    old = [x for x in evidence if x.startswith("转发") and x.split()[-1] in ("5", "6")]
    more = [x for x in evidence if x not in old]
    yield (
        "mixed",
        lines[: q + 1]
        + old[:1]
        + proposals[:2]
        + lines[q + 1 : q + 2]
        + old[1:]
        + proposals[2:]
        + lines[q + 2 : dm]
        + more
        + lines[end:],
    )
    yield "one", lines


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", action="store_true")
    p.add_argument("order", choices=["first", "mixed", "one"])
    p.add_argument("directory", type=Path)
    args = p.parse_args()
    args.port = None
    lines = dict(routes())[args.order]
    with (
        (args.directory / (args.order + ".log")).open("w") as trace,
        contextlib.redirect_stdout(trace),
        play.service(args) as url,
        httpx.Client(base_url=url, timeout=45, trust_env=False) as api,
    ):
        game = play.Game(api, 7821)
        for line in lines:
            game.run(line)
            if game.s["ending"]:
                break
        game.finish()
        result = dict(
            order=args.order,
            matches=game.info["matches"],
            ending=game.s["node"],
            bound=game.s["bound"],
            scores=game.info["scores"],
            exited=game.info["exited"],
            counts=game.info["counts"],
        )
    print(result)
    assert (
        "all_firm" in result["matches"]
        and result["ending"] == "C"
        and len(result["exited"]) == 4
    )
    if args.model:
        (Path(__file__).parent / (args.order + ".json")).write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        )


if __name__ == "__main__":
    main()
