"""python rejudge.py <dir>  — rerun the review on <dir>/rows.json and rewrite result.json (play is not repeated)."""
import json, sys
from pathlib import Path
import bench  # noqa: F401  (paths and env)
import review, run

d = Path(sys.argv[1])
res = json.loads((d / "result.json").read_text()) if (d / "result.json").exists() else {}
rows = res["rows"] if res else json.loads((d / "rows.json").read_text())
todo = [r for r in rows if r["reply"] and r.get("judge") in (None, "error")]
review.judge_rows(todo)
res.update(summary=run.summarize(rows), rows=rows)
(d / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
print(json.dumps(res["summary"], ensure_ascii=False))
