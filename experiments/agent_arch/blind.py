from summarize import DATA, D, csv, json, load, random


def build():
    with open(DATA / "metrics.csv") as f:
        rows = list(csv.DictReader(f))[:390]
    plans = sorted(set(x["p"] for x in rows))
    rank = sorted(
        plans,
        key=lambda p: -sum(int(x["win"]) - int(x["loss"]) for x in rows if x["p"] == p),
    )
    print(rank)
    pool = load("single")
    scenes = load("cases")
    rng = random.Random(412)
    # Four cases per act, with the left position balanced across the page.
    ids = []
    for act in "12345":
        ids += rng.sample(
            sorted(
                k for k, v in scenes.items() if k.startswith("S") and v["act"] == act
            ),
            4,
        )
    rng.shuffle(ids)
    sides = [0, 1] * 10
    rng.shuffle(sides)
    key = {}
    items = []
    for k, i in zip(ids, sides):
        s = scenes[k]
        order = [rank[i], rank[1 - i]]
        key[k] = order
        items.append(
            [
                k,
                s["who"],
                s["ch"],
                s["fact"],
                s["msg"],
                s["task"],
                *[pool[k + p]["line"] for p in order],
            ]
        )
    (DATA / "blind_key.json").write_text(
        json.dumps(key, ensure_ascii=False, indent=2) + "\n"
    )
    (D / "blind.html").write_text(
        (D / "page.in")
        .read_text()
        .replace(
            "__DATA__", json.dumps(items, ensure_ascii=False).replace("<", "\\u003c")
        )
    )


if __name__ == "__main__":
    build()
