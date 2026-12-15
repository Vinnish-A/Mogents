"""Verify the archived replay and blind mapping without calling a model."""

import hashlib
import json
import re
import csv
from collections import Counter
from audit import GROUPS, audit
from generate import (
    HERE,
    SCENES,
    PARENTS,
    REVIEW,
    FORMAT,
    persona,
    prompt,
    user,
    encode,
)
from selective import prepare


def read(name):
    return [json.loads(s) for s in (HERE / name).read_text().splitlines()]


def main():
    outputs = read("outputs.jsonl")
    flags = read("audit.jsonl")
    results = {(x["id"], x["group"]): x for x in outputs}
    assert (
        len(results) == len(outputs) == len(flags) == len(SCENES) * len(GROUPS) == 350
    )
    ballots = json.loads((HERE / "review-key.json").read_text())
    page = (HERE / "blind.html").read_text()
    rows = json.loads(re.search(r"const questions=(.+);$", page, re.M)[1])
    assert len(rows) == len(SCENES)
    tab = list(
        csv.DictReader(
            (HERE / "blind.csv")
            .read_text(encoding="utf-8-sig")
            .splitlines(keepends=True)
        )
    )
    assert len(tab) == sum(len(q["options"]) for q in rows)
    for question in rows:
        i = question["id"]
        assert question["scene"] == SCENES[i]
        assert sorted(sum(ballots[i], [])) == list(GROUPS)
        assert len(ballots[i]) == len(question["options"])
        for n, groups in enumerate(ballots[i]):
            opt = question["options"][n]
            assert all(results[i, g]["lines"] == opt for g in groups)
            assert [
                r["候选（分行代表分发）"]
                for r in tab
                if r["题号"] == i and int(r["本题编号"]) == n + 1
            ] == ["\n".join(opt)]
    texts = set()
    for obj, checks in zip(outputs, flags):
        i, g = obj["id"], obj["group"]
        r = SCENES[i]
        assert i == checks["id"] and g == checks["group"]
        assert json.loads(obj["raw"])["replies"] == obj["lines"]
        assert all(isinstance(line, str) and line.strip() for line in obj["lines"])
        assert audit(r, obj["lines"]) == (checks["flags"], checks["hits"])
        data = user(r)
        if g in PARENTS:
            sysmsg = REVIEW + "\n" + persona(r) + "\n" + FORMAT
            data += "\n候选：" + encode(results[i, PARENTS[g]]["lines"])
        elif g == "G":
            check = prepare(r, results[i, "C"]["lines"])
            assert bool(check) == obj["reviewed"]
            if not check:
                assert results[i, "C"]["raw"] == obj["raw"]
                sysmsg = prompt("C", r)
            else:
                sysmsg, data = check
        else:
            sysmsg = prompt(g, r)
        assert obj["input"] == data
        assert hashlib.sha256(sysmsg.encode()).hexdigest() == obj["system_sha256"]
        texts.add(sysmsg)

    def norm(t):
        return re.sub(r"[\W_]+", "", t.lower())

    source = norm("\n".join(texts))
    assert len({norm(s["来句"]) for s in SCENES.values()}) == 50
    assert not any(norm(s["来句"]) in source for s in SCENES.values())
    assert not any(
        k in page
        for k in ("system_sha256", "review-key", "deepseek", '"group"', '"reviewed"')
    )
    print("Verified", len(results), "outputs and", len(tab), "blind options")
    for g in GROUPS:
        group = [r for r in flags if r["group"] == g]
        counts = Counter(t for r in group for t in r["flags"])
        n = sum(
            bool(set(r["flags"]) & {"逗号粘连", "空格断句", "碎句号", "断句复核"})
            for r in group
        )
        print(g, counts, "断句复核并集", n)


if __name__ == "__main__":
    main()
