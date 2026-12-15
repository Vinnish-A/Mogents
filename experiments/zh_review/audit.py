"""Offline indicators only. Nothing here edits a generated string."""

from collections import Counter
import json
import re
from generate import HERE, RAW, ROOT, SCENES, show, sources, encode

GROUPS = "ABCDEFG"
SECTION = (
    show(ROOT, "42bda30:research/reports/v5-human-prompting.md")
    .split("## 9. Banned phrases")[1]
    .split("## 10.")[0]
)
PATTERNS = {
    k: [p.replace("…", r"[^。！？]*") for p in text.split(" / ")]
    for k, text in re.findall(r"^\*\*([ABCDEIJ])\..*?:\*\* (.+)$", SECTION, re.M)
}
PATTERNS["F"] = [
    r"不是[^，。]{1,12}[，,]?(而)?是",
    r"并非.*而是",
    r"与其.*不如",
    r"不仅.*(更|还)",
    r"(不\S{1,4}，){2,}",
    r"——|「|」|\*\*|^#|^- |^\d\.",
    r"：.*(?:、|[12][.、])",
]
PATTERNS["G"] = [r"(?!（小声）)[（(][^）)]{1,12}[）)]", r"\*[^*]{1,10}\*"]
SPACE = r"(?<=[一-鿿])\s+(?=[一-鿿])"
PATTERNS["H"] = [
    r"(?<![a-z])TA(?![a-z])",
    r"回课|时段|我会一直|我都记得|我记得你|我在看着你|逃不掉|我知道你在|一直在等你",
    r"捏[，。！？～]?$|～|~",
    SPACE,
]
assert set(PATTERNS) == set("ABCDEFGHIJ")
NAMES = [
    "§9",
    "逗号粘连",
    "空格断句",
    "碎句号",
    "角色标点",
    "字数",
    "条数",
    "口癖",
    "断句复核",
]
GRAY = {1: (4, 12), 2: (5, 13), 3: (1, None), 4: (4, 10), 5: (4, 10)}


def limits(row):
    who = row["角色"]
    if who == "玩家":
        return (*GRAY[int(row["幕"])], 1)
    if who == "路人":
        return 1, 12, 1
    v = sources()[2]["personas"][who]["voice_linter"]
    return 1, v["max_chars"], v["max_lines"] if row["频道"] in ("公屏", "私聊") else 1


def audit(row, lines):
    who = row["角色"]
    act = int(row["幕"])
    lo, hi, count = limits(row)
    tags = set()
    hits = {}
    if not 1 <= len(lines) <= count:
        tags.add("条数")
    for j, t in enumerate(lines):
        for k, patterns in PATTERNS.items():
            for p in patterns:
                match = re.search(p, t, re.I)
                if match:
                    hits.setdefault(k, []).append(match[0])
        if j and t.endswith("。") and lines[j - 1].endswith("。"):
            hits.setdefault("F", []).append("连续两条句号结尾")
        if len(re.findall("[，,]", t)) >= 2:
            tags.add("逗号粘连")
        if re.search(SPACE, t):
            tags.add("空格断句")
        if re.search(r"[^。]。(?=[^。])", t):
            tags.add("碎句号")
        n = len(re.sub(r"\s", "", t))
        if n < lo or (hi and n > hi):
            tags.add("字数")
        if who not in ("玩家", "路人"):
            v = sources()[2]["personas"][who]["voice_linter"]
            wrong = any(c in t for c in v["forbidden_chars"] if c not in ("w", "哈"))
            wrong |= ("？" if who == "芝士焗饭" else "?") in t
            if who == "夜航":
                wrong |= bool(re.search(r"[,，。！!?？、；;]", t))
            if who == "芝士焗饭":
                wrong |= "…" in t
            if who == "27":
                wrong |= "。" in t and t != "。"
            if wrong:
                tags.add("角色标点")
            if (
                (
                    who == "芝士焗饭"
                    and ("哈哈哈" in t or (act >= 3 and "w" in t.lower()))
                )
                or (who == "27" and re.search("[哈呀呢啦哦]|w", t))
                or (who == "夜航" and row["频道"] == "公屏" and t not in ("嗯", "嗯嗯"))
                or (who == "寞寞" and act >= 4 and re.search("[呀呢啦呗哦]$", t))
            ):
                tags.add("口癖")
        if re.search(
            r"[一-鿿]{19,}|[，,、；;]{2}|^[，,、；;]|[，,、；;]$|(?:因为|但是|所以|不过|然后)$",
            t,
        ):
            tags.add("断句复核")
    if hits:
        tags.add("§9")
    return [n for n in NAMES if n in tags], hits


def load(g, i):
    return json.loads((RAW / f"{g}{i}.json").read_text())


def report():
    data = []
    metrics = []
    for g in GROUPS:
        counts = Counter()
        for i, row in SCENES.items():
            record = load(g, i)
            assert (record["id"], record["group"]) == (i, g)
            assert json.loads(record["raw"])["replies"] == record["lines"]
            tags, hits = audit(row, record["lines"])
            counts.update(tags)
            data.append(record)
            metrics.append(dict(id=i, group=g, flags=tags, hits=hits))
        print(g, *(counts[k] for k in NAMES))
    for name, records in [("outputs", data), ("audit", metrics)]:
        (HERE / (name + ".jsonl")).write_text(
            "".join(encode(x) + "\n" for x in records)
        )
    for g, base in [("D", "A"), ("F", "C"), ("G", "C")]:
        print(
            g,
            "changed",
            sum(load(g, i)["lines"] != load(base, i)["lines"] for i in SCENES),
        )


if __name__ == "__main__":
    report()
