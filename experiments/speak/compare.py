"""python compare.py <dir>... [--fails]  — table of result.json summaries; --fails lists judged failures and wrong decisions."""
import json, sys
from pathlib import Path

import importlib

args = [a for a in sys.argv[1:] if not a.startswith("--")]


def labels(name):
    mod = importlib.import_module(name)
    return {(sc["node"], sc["name"], k): t for sc in mod.S for k, t in enumerate(sc["turns"])}


def load(d):
    """Rescore against the current labels; rows whose input text has since changed are dropped."""
    import run
    r = json.loads((Path(d) / "result.json").read_text())
    CURRENT = labels(r.get("set", "cases"))
    rows = []
    for row in r["rows"]:
        t = CURRENT.get((row["node"], row["case"], row["k"]))
        if not t or t["text"] != row["text"]:
            continue
        row["expect"] = t
        row["ok"], row["rok"] = run.check(t, row["ops"], bool(row["reply"]), row["decision"])
        rows.append(row)
    r["rows"] = rows
    r["summary"] = run.summarize(rows)
    return r

cols = ["决策对", "该回漏回", "该静却说", "判不合格", "分歧", "人话不合格", "人话均分", "中位秒", "P90秒", "调用/轮", "入tok", "出tok", "思考tok", "报错"]
print("| 组 | " + " | ".join(cols) + " |")
print("|" + "---|" * (len(cols) + 1))
for d in args:
    r = load(d)
    s = r["summary"]
    print(f"| {Path(d).name} ({r['arm']}) | {s['decision_ok']}/{s['decision_n']} | {s['missed']}/{s['expect_reply']} | "
          f"{s['spoke_when_silent']}/{s['expect_silent']} | {s['judge_fail']}/{s['judged']} | {s['judge_dispute']} | {s.get('voice_fail', '-')}/{s['judged']} | {s.get('voice_avg', '-')} | "
          f"{s['p50']} | {s['p90']} | {s['calls']} | {s['tok_in']} | {s['tok_out']} | {s['tok_think']} | {s['errors']} |")
if "--fails" in sys.argv:
    for d in args:
        print("\n##", d)
        for row in load(d)["rows"]:
            bad = []
            if not row["ok"]:
                bad.append(f"决策 want={row['expect'].get('want')} deny={row['expect'].get('deny')} 实际={row['ops']}")
            if row["rok"] is False:
                bad.append("该回漏回" if row["expect"]["reply"] == "yes" else "该静却说")
            if row.get("judge") in ("fail", "dispute"):
                bad.append(f"{row['judge']} {row.get('judge_items')} {json.dumps(row.get('judge_why'), ensure_ascii=False)[:160]}")
            if row.get("voice", 5) < 4:
                bad.append(f"人话{row['voice']} {row.get('voice_why', '')[:120]}")
            if row["err"]:
                bad.append(row["err"])
            if bad:
                print(f"- [{row['node']}/{row['case']}#{row['k']}] {row['channel']} 「{row['text']}」→ {row['speaker']}：{''.join(row['reply'])} ｜ " + "；".join(bad))
