"""python nodes.py <dir>... — decision accuracy per node (current labels), for subset comparisons."""
import sys, collections
from compare import load
for d in sys.argv[1:]:
    c = collections.defaultdict(lambda: [0, 0])
    for r in load(d)["rows"]:
        c[r["node"]][0] += r["ok"]; c[r["node"]][1] += 1
    print(d, " ".join(f"{k}:{a}/{b}" for k, (a, b) in sorted(c.items())))
