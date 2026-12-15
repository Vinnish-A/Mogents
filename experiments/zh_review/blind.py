"""Create a self-contained, unlabelled ballot. The private mapping stays outside the page."""

from collections import Counter
from pathlib import Path
import json
import csv
import hashlib
import secrets
import sys

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "outputs.jsonl"
KEY = HERE / "review-key.json"
GROUPS = "ABCDEFG"


def build():
    rows = list(
        csv.DictReader((HERE / "scenes.tsv").read_text().splitlines(), delimiter="\t")
    )
    data = {
        (v["id"], v["group"]): v["lines"]
        for v in map(json.loads, OUTPUT.read_text().splitlines())
    }
    assert len(data) == len(rows) * len(GROUPS)
    rng = secrets.SystemRandom()
    key = json.loads(KEY.read_text()) if KEY.exists() else {}
    questions = []
    for i, row in enumerate(rows, 1):
        num = f"{i:02}"
        same = {}
        for g in GROUPS:
            same.setdefault(tuple(data[num, g]), []).append(g)
        if num not in key:
            order = list(same.values())
            rng.shuffle(order)
            key[num] = order
        options = [data[num, group[0]] for group in key[num]]
        assert [same[tuple(lines)] for lines in options] == key[num]
        questions.append({"id": num, "scene": row, "options": options})
    KEY.write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n")
    encoded = json.dumps(questions, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    version = hashlib.sha256(encoded.encode()).hexdigest()[:12]
    html = (
        (HERE / "ballot.template")
        .read_text()
        .replace("__QUESTIONS__", encoded)
        .replace("__VERSION__", version)
    )
    (HERE / "blind.html").write_text(html)
    with (HERE / "blind.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "题号",
                "幕",
                "频道",
                "角色",
                "现场",
                "来句",
                "任务",
                "本题编号",
                "候选（分行代表分发）",
                "偏好",
                "备注",
            ]
        )
        for q in questions:
            r = q["scene"]
            for n, lines in enumerate(q["options"], 1):
                writer.writerow(
                    [
                        q["id"],
                        *[r[k] for k in ("幕", "频道", "角色", "现场", "来句", "任务")],
                        n,
                        "\n".join(lines),
                        "",
                        "",
                    ]
                )
    return version, key


def tally(file):
    import re

    version = re.search(
        "const version='([a-f0-9]+)'", (HERE / "blind.html").read_text()
    )[1]
    key = json.loads(KEY.read_text())
    ballot = json.loads(Path(file).read_text())
    assert ballot["version"] == version
    votes = Counter()
    pairs = {name: Counter() for name in ("DA", "FC", "GC")}
    rejected = 0
    total = 0
    for num, answer in ballot["answers"].items():
        if answer.get("none"):
            rejected += 1
        elif answer["pick"]:
            for n in answer["pick"]:
                votes.update(key[num][n - 1])
        else:
            continue
        selected = {g for n in answer["pick"] for g in key[num][n - 1]}
        for (left, right), counts in pairs.items():
            if any(left in item and right in item for item in key[num]):
                counts["相同"] += 1
            elif left in selected and right in selected:
                counts["并列"] += 1
            elif left in selected or right in selected:
                counts[left if left in selected else right] += 1
            else:
                counts["均未选"] += 1
        total += 1
    print(
        "已评",
        total,
        "全部不选",
        rejected,
        "各组入选题数",
        {g: votes[g] for g in GROUPS},
    )
    for pair, counts in pairs.items():
        print(pair, dict(counts))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        tally(sys.argv[1])
    else:
        print(build()[0])
