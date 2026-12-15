"""Recompute correctness, median and nearest-rank p95 without network calls."""

import csv
import math
import statistics
from pathlib import Path

D = Path(__file__).parent


def read(label):
    with (D / (label + ".csv")).open() as f:
        return list(csv.DictReader(f))


def describe(rows):
    times = sorted(int(r["ms"]) for r in rows)
    correct = sum(r["expected"] == r["actual"] for r in rows)
    print(
        f"{correct}/{len(rows)} ({correct / len(rows):.1%})",
        statistics.median(times),
        times[math.ceil(0.95 * len(times)) - 1],
        sum(int(r["fallback"]) for r in rows),
    )


def report(label):
    rows = read(label)
    forwards = read("forward_" + label)
    assert len(rows) == 180 and len(forwards) == 30
    print(label, "accuracy p50_ms p95_ms fallback")
    for g in dict.fromkeys(r["group"] for r in rows):
        subset = [r for r in rows if r["group"] == g]
        assert len(subset) == 30
        print(g, end=" ")
        describe(subset)
    for k, subset in [
        ("forward", forwards),
        ("first", rows),
        ("all", rows + forwards),
        ("positive-ms>=100", [r for r in rows + forwards if int(r["ms"]) >= 100]),
    ]:
        print(k, end=" ")
        describe(subset)
    for g, uncertain, wrong in [
        ("stay", "evade", {"accept"}),
        ("public", "-", {"offence", "meme"}),
        ("pact", "-", None),
        ("signal", "-", {"signal"}),
    ]:
        group = [r for r in rows if r["group"] == g and r["expected"] == uncertain]
        print(
            g,
            "false positives",
            sum(r["actual"] in wrong if wrong else r["actual"] != "-" for r in group),
            "of",
            len(group),
        )
    print(
        "credited",
        sum(int(r["delta"]) > 0 for r in forwards if r["expected"] != "irrelevant"),
    )
    print(
        "incorrectly credited",
        sum(int(r["delta"]) != 0 for r in forwards if r["expected"] == "irrelevant"),
    )
    print(
        "mismatches", [r["id"] for r in rows + forwards if r["expected"] != r["actual"]]
    )


if __name__ == "__main__":
    for label in ("before", "after"):
        report(label)
    for label in ("extra", "extra_check"):
        for group in ("stay", "public"):
            print(label, group, end=" ")
            describe([r for r in read(label) if r["group"] == group])
