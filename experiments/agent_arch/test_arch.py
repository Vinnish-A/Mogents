import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from summarize import DATA, load, row, style, winner


def test_cases():
    cases = load("cases")
    assert [sum(k.startswith(g) for k in cases) for g in "SAM"] == [50, 15, 60]
    assert all(s["ban"] and s["task"] and s["fact"] for s in cases.values())
    assert "一直亮着" in cases["S42"]["fact"]


def test_pairs():
    pairs = load("pairs")
    assert len(pairs) == 1950
    for v in pairs.values():
        k, a, b = v["id"], v["a"], v["b"]
        assert k + b + "_" + a in pairs
        assert winner(v) in (a, b, None)
    assert len(load("audits")) == 130
    assert len(load("chat_review")) == 20


def test_contract():
    cases = load("cases")
    singles = load("single")
    turns = [
        x
        for group in ("sessions", "sessions0")
        for v in load(group).values()
        for x in v["turns"]
    ]
    assert len(singles) == 390 and len(turns) == 240
    for v in [*singles.values(), *turns]:
        s = cases[v["id"]]
        assert v["obj"].get("action") == s["action"]
        assert ("action" in v["obj"]) == bool(s["action"])
        assert 1 <= len(v["attempts"]) <= 2
        assert row(v)["calls"] <= 6
        if v["p"] == "P4":
            assert v["attempts"][0]["calls"][0]["reason"] > 0
        if not v["fallback"]:
            assert v["line"] == v["attempts"][-1]["line"]


def test_style():
    assert style("行 就比划两下")[0]
    assert style("门没开。别怕。她在。")[1]
    assert style("他来了……")[2]
    assert style("希望对你有帮助")[3]
    assert not any(style("哈哈哈，刚好我也在等外卖"))


def test_blind():
    key = json.loads((DATA / "blind_key.json").read_text())
    assert len(key) == 20 and len({tuple(sorted(v)) for v in key.values()}) == 1
    assert sum(x[0] == next(iter(key.values()))[0] for x in key.values()) == 10
