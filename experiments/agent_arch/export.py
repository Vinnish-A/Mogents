"""Export only synthetic cases, completions and whitelisted measurements."""

from gateway import cfg
from run import STATE, cases, dump, read
from sessions import scripts
from summarize import DATA

DATA.mkdir(exist_ok=True)


def save(name, records):
    payload = "".join(
        dump({"key": k, "data": records[k]}) + "\n" for k in sorted(records)
    )
    if cfg.api_key in payload:
        raise ValueError("credential in dataset")
    (DATA / (name + ".jsonl")).write_text(payload)


if __name__ == "__main__":
    save("cases", {**cases, **{s["id"]: s for _, turns, _ in scripts() for s in turns}})
    for name, n in [
        ("single", 390),
        ("sessions", 20),
        ("sessions0", 20),
        ("chat_review0", 20),
        ("pairs", 1950),
        ("audits", 130),
        ("chat_review", 20),
    ]:
        rows = read(name)
        assert len(rows) == n
        save(name, rows)
    print("requests", len((STATE / "requests").read_text().splitlines()) + 7)
