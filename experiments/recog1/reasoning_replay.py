"""Generate two play.py routes from the fourth playtest's exact messages."""

import csv
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
routes = here.parents[2] / "tools/playtest/routes"
with (here / "reasoning.tsv").open() as f:
    messages = {int(step): text for step, _, _, text in csv.reader(f, delimiter="\t")}


def build(second):
    lines = (
        (routes / ("alone.txt" if second else "all_firm.txt")).read_text().splitlines()
    )
    lines[lines.index("等到超时")] = "点动作 " + messages[17]
    lines[lines.index("私聊 27 我这边她一直在写字，没喝水")] = (
        "私聊 27 " + messages[35 if second else 33]
    )
    lines[lines.index("点动作 喝水")] = "点动作 " + messages[49]
    if second:
        lines[lines.index("公屏 我愿意") :] = [
            "公屏 " + messages[139],
            "演到选择",
            "等到超时",
        ]
        return lines
    for old, step in [
        ("提问 小林是哪天走的？", 61),
        ("私聊 27 我在公屏发救我，你就断网，好吗？", 90),
        ("私聊 芝士焗饭 我救过你", 101),
        ("私聊 小满 去看412回放考研", 114),
        ("私聊 小满 我陪你一起退网", 117),
        ("私聊 夜航 下一个就是你", 128),
        ("公屏 我不愿意", 138),
    ]:
        prefix = old.split(" ", 2 if old.startswith("私聊") else 1)[:-1]
        lines[lines.index(old)] = " ".join([*prefix, messages[step]])
    # Stay in the evidence-gathering beat through the first two forwards.
    transition = lines.pop(lines.index("下一段 确认", lines.index("下一段 确认") + 1))
    lines.insert(lines.index("转发 27 6") + 1, transition)
    return lines


if __name__ == "__main__":
    for i in (0, 1):
        (Path(sys.argv[1]) / f"reasoning{i}.txt").write_text("\n".join(build(i)) + "\n")
