"""python run.py --arm <name> --cases all|node1,node2|name-prefix --out <dir> [--jobs 8] [--no-judge]

Writes <dir>/result.json: {"arm", "summary", "rows": [...]}. One row per player turn.
"""
import argparse, asyncio, importlib, json, re, statistics, time
from pathlib import Path

import bench
from bench import mc, turns
import cases


def ops_since(session, n):
    out = []
    for row in session.records[n:]:
        c = row["command"]
        if c["op"] == "report":
            out.append("report:" + c["event"]["type"])
        elif c["op"] == "choice":
            out.append("choice:" + c.get("name", ""))
    return out


def check(turn, ops, replied, decision, speaker=None, replied_lines=()):
    plot = [o for o in ops if o.startswith(cases.PLOT) and not o.startswith(cases.HARMLESS)]
    ok = True
    if "want" in turn:
        ok = any(w in o for w in turn["want"] for o in ops + ["decision:" + str(decision)])
    if "deny" in turn and any(d in o for d in turn["deny"] for o in plot):
        ok = False
    # A meme gets a few words at most, or nothing.
    if turn.get("cold") and replied and len(re.sub(r"[^\u4e00-\u9fff]", "", "".join(replied_lines))) > 6:
        ok = False
    # Someone else was named: the host may stay quiet but never answers in his place.
    if turn.get("not_host") and replied and speaker == "寞寞":
        ok = False
    return ok, {"yes": replied, "no": not replied}.get(turn["reply"])


async def prepare(sc, i, graph):
    # Jumps are synchronous and slow; do them all before any timed turn so they never block the event loop.
    sid = f"sx{i}"
    room = mc.room(sid)
    room.session = mc.Session(mc.script(), 7 + i)
    room.jump(sc["node"], graph)
    await room.finish_messages()
    if sc["qbox"]:
        room.session.state.values["box"] = "open"
        room.session.state.values["quota"] = 9
    return room


async def scenario(sc, i, room, sem):
    async with sem:
        sid = room.sid
        room.reset_clock()
        rows = []
        for k, t in enumerate(sc["turns"]):
            s = room.session
            n, nd = len(s.records), len(s.dialogue)
            meter = []
            bench.METER.set(meter)
            bench.TURN.set({})
            req = turns.Step(sid=sid, channel=t["channel"], text=t["text"], paid=t.get("paid", False),
                             forwarded_qbox=t.get("forward"), message_id=f"m{i}-{k}")
            t0 = time.perf_counter()
            try:
                out, err = await turns.play(room, req), ""
            except Exception as e:
                out, err = {}, f"{type(e).__name__}: {e}"[:200]
            ms = (time.perf_counter() - t0) * 1000
            s = room.session
            ops = ops_since(s, n)
            reply = [x for x in out.get("reply", []) if x]
            ok, rok = check(t, ops, bool(reply), out.get("decision"), out.get("speaker"), reply)
            rows.append(dict(
                case=sc["name"], node=sc["node"], k=k, channel=t["channel"], text=t["text"], expect=t,
                decision=out.get("decision"), ops=ops, reply=reply, speaker=out.get("speaker"),
                silent=out.get("silent"), failure=out.get("failure"),
                others=[dict(who=r["line"].get("actor", "?"), ch=r["line"]["channel"], text=r["line"]["text"])
                        for r in s.dialogue[nd:] if r["line"]["text"] not in reply],
                ms=round(ms), calls=meter, err=err, ok=ok, rok=rok,
                history=[dict(who=r["line"].get("actor") or "玩家", ch=r["line"]["channel"], text=r["line"]["text"])
                         for r in s.dialogue[max(0, nd - 12):]]))
        mc.rooms.pop(sid, None)
        return rows


def summarize(rows):
    lat = sorted(r["ms"] for r in rows)
    yes = [r for r in rows if r["expect"]["reply"] == "yes"]
    no = [r for r in rows if r["expect"]["reply"] == "no"]
    judged = [r for r in rows if r.get("judge") in ("pass", "fail", "dispute")]
    per = lambda f: round(sum(c[f] for r in rows for c in r["calls"]) / len(rows))
    return dict(
        turns=len(rows),
        decision_ok=sum(r["ok"] for r in rows), decision_n=len(rows),
        missed=sum(not r["reply"] for r in yes), expect_reply=len(yes),
        spoke_when_silent=sum(bool(r["reply"]) for r in no), expect_silent=len(no),
        replies=sum(bool(r["reply"]) for r in rows),
        judge_fail=sum(r["judge"] == "fail" for r in judged), judge_dispute=sum(r["judge"] == "dispute" for r in judged),
        judged=len(judged),
        voice_fail=sum(r["voice"] < 4 for r in judged if "voice" in r),
        voice_avg=round(sum(r["voice"] for r in judged if "voice" in r) / max(1, sum("voice" in r for r in judged)), 2),
        p50=round(statistics.median(lat) / 1000, 2), p90=round(lat[max(0, int(len(lat) * 0.9) - 1)] / 1000, 2),
        calls=round(sum(len(r["calls"]) for r in rows) / len(rows), 2),
        tok_in=per("p"), tok_out=per("c"), tok_think=per("r"),
        errors=sum(bool(r["err"]) for r in rows),
    )


def pick(spec):
    if spec == "all":
        return cases.S
    keys = spec.split(",")
    return [sc for sc in cases.S if sc["node"] in keys or any(sc["name"].startswith(k) for k in keys)]


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True)
    ap.add_argument("--cases", default="all")
    ap.add_argument("--set", default="cases", help="case module: cases or holdout")
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--no-judge", action="store_true")
    a = ap.parse_args()
    global cases
    cases = importlib.import_module(a.set)
    bench.install(a.arm)
    graph = mc.jump_graph()
    sem = asyncio.Semaphore(a.jobs)
    t = time.time()
    chosen = pick(a.cases)
    rooms = [await prepare(sc, cases.S.index(sc), graph) for sc in chosen]
    print(f"jumped {len(rooms)} scenarios in {time.time() - t:.0f}s", flush=True)
    # Production keeps warm keep-alive sockets; open them before timing so the first wave is not a cold start.
    await asyncio.to_thread(bench.dialogue.client().warm, a.jobs * 2)
    t = time.time()
    res = await asyncio.gather(*(scenario(sc, cases.S.index(sc), room, sem) for sc, room in zip(chosen, rooms)))
    rows = [r for x in res for r in x]
    print(f"{a.arm}: {len(rows)} turns in {time.time() - t:.0f}s", flush=True)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "rows.json").write_text(json.dumps(rows, ensure_ascii=False))
    if not a.no_judge:
        import review
        await asyncio.to_thread(review.judge_rows, rows)
    summary = summarize(rows)
    (out / "result.json").write_text(json.dumps(dict(arm=a.arm, cases=a.cases, set=a.set, summary=summary, rows=rows),
                                                ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
