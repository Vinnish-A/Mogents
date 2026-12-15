"""Offline aggregation. Count a win only when both orientations agree."""

import csv
import json
import math
import random
import re
from collections import Counter
from itertools import combinations
from pathlib import Path
from statistics import mean, median

D = Path(__file__).resolve().parent
DATA = D / "results"


def load(name):
    return {
        r["key"]: r["data"]
        for r in map(json.loads, (DATA / (name + ".jsonl")).read_text().splitlines())
    }


def style(t):
    return [
        bool(re.search(x, t))
        for x in [
            r"[一-龥]\s+[一-龥]",
            r"(?:^|[。！？])(?:[^，。！？]{1,5}。){2}[^，。！？]{1,5}。?$",
            r"(?:…|\.{3})+$",
            r"很高兴认识你|希望对你有帮助|加油哦|欢迎来到|我记下了|^收到[，。！]?$|^明白了[，。！]?$|：.*[，、]|仿佛|一丝|不禁|嘴角微微|不是.{0,20}而是|我一直都在|稳稳接住|这就够了|[（(「」]|——|\*\*|^#|出门在外.{0,6}什么都|(.{2})[^。，]{1,5}，\1[^。，]{1,5}，\1|[呢哦啦][。！？].+[呢哦啦][。！？]?$|[？?].+[？?]",
        ]
    ]


def row(r):
    calls = [c for a in r["attempts"] for c in a["calls"]]
    err = r["attempts"][0]["errors"]
    return dict(
        id=r["id"],
        p=r["p"],
        ms=r["ms"],
        tin=sum(c.get("tin", 0) for c in calls),
        tout=sum(c.get("tout", 0) for c in calls),
        reason=sum(c.get("reason", 0) for c in calls),
        calls=len(calls),
        retry=int(len(r["attempts"]) > 1),
        fallback=int(r["fallback"]),
        schema=int(bool(set(err) & {"parse", "schema", "action"})),
        ban=int("ban" in err),
        obey=int("obey" in err),
        **dict(zip(["spaces", "short", "ellipsis", "ai"], map(int, style(r["line"])))),
    )


def overview(rows):
    times = sorted(x["ms"] for x in rows)
    print(
        "n p50 p95 in out",
        len(rows),
        round(median(times)),
        round(times[math.ceil(0.95 * len(rows)) - 1]),
        round(mean(x["tin"] for x in rows)),
        round(mean(x["tout"] for x in rows)),
        {
            k: sum(x[k] for x in rows)
            for k in rows[0]
            if type(rows[0][k]) is int and k not in ["tin", "tout"]
        },
    )


def winner(r):
    return {"甲": r["a"], "乙": r["b"], "平": None}[r["result"]["pick"]]


def main():
    single = load("single")
    pairs = load("pairs")
    audits = load("audits")
    sessions = load("sessions")
    reviews = load("chat_review")
    assert [len(x) for x in (single, pairs, audits, sessions, reviews)] == [
        390,
        1950,
        130,
        20,
        20,
    ]
    plans = sorted({x["p"] for x in single.values()})
    ids = sorted({x["id"] for x in single.values()})
    stats = {}
    for k, v in single.items():
        x = stats[k] = row(v)
        flags = [
            set(a["result"][str(a["order"].index(v["p"]))])
            for a in (audits[v["id"] + str(i)] for i in range(2))
        ]
        for code in "TLORMI":
            x[code] = int(code in flags[0] & flags[1])
        x.update(win=0, loss=0, split=0, tie=0)
    for a, b in combinations(plans, 2):
        tally = Counter()
        for k in ids:
            w, z = [winner(pairs[k + i + "_" + j]) for i, j in [(a, b), (b, a)]]
            result = "split" if w != z else w or "tie"
            tally[result] += 1
            for p in (a, b):
                stats[k + p][
                    result
                    if result in ("split", "tie")
                    else "win"
                    if result == p
                    else "loss"
                ] += 1
        print(a, b, tally)
    rows = list(stats.values())
    for p in plans:
        sel = [x for x in rows if x["p"] == p]
        print(p, end=" ")
        overview(sel)
        print(
            "audit",
            [
                (x["id"], "".join(k for k in "TLORMI" if x[k]))
                for x in sel
                if any(x[k] for k in "TLORMI")
            ],
        )
        print(
            "by group",
            [
                (
                    sum(x["win"] for x in sel if x["id"][0] == g),
                    sum(x["loss"] for x in sel if x["id"][0] == g),
                )
                for g in "SA"
            ],
        )
    reviews0 = load("chat_review0")
    for sessions, reviews_group in [(sessions, reviews), (load("sessions0"), reviews0)]:
        for m in ("重建", "持续"):
            subset = []
            for key, v in sessions.items():
                if v["mode"] != m:
                    continue
                for j, r in enumerate(v["turns"], 1):
                    x = row(r)
                    x["mode"] = m
                    for code in "TLORMICD":
                        x[code] = int(code in reviews_group[key]["result"][str(j)])
                    subset.append(x)
            print(subset[0]["p"], m, end=" ")
            overview(subset)
            rows += subset
    with open(DATA / "metrics.csv", "w") as f:
        w = csv.DictWriter(
            f,
            lineterminator="\n",
            fieldnames=list(dict.fromkeys(k for x in rows for k in x)),
        )
        w.writeheader()
        w.writerows(rows)
    print(
        "total",
        7
        + sum(x["calls"] for x in rows)
        + sum(
            len(v["calls"])
            for g in (pairs, audits, reviews, reviews0)
            for v in g.values()
        ),
    )
    # Paired resampling by scene preserves dependencies between opponents.
    rng = random.Random(868)
    for a, b in combinations(plans, 2):
        delta = [
            sum(
                sign * (stats[k + p]["win"] - stats[k + p]["loss"])
                for p, sign in [(a, 1), (b, -1)]
            )
            for k in ids
        ]
        draws = sorted(sum(rng.choices(delta, k=len(ids))) for _ in range(5000))
        print(a, b, sum(delta), draws[125], draws[4874])


if __name__ == "__main__":
    main()
