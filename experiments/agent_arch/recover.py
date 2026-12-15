"""Reissue missing audit ballots only. Keep the failed calls in the trace."""

import score
from run import STATE, read, dump

if __name__ == "__main__":
    score.single = read("single")
    rows = read("audits")
    assert len(rows) == 130
    for key, v in rows.items():
        if v["result"] is None:
            r = score.audit(v["id"], v["order"])
            r["calls"] = v["calls"] + r["calls"]
            with open(STATE / "audits", "a") as f:
                print(dump(dict(key=key, data=r)), file=f)
