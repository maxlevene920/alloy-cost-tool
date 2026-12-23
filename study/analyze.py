"""Pass rates with 95% intervals, and paired tests on the same tasks. Run: python analyze.py traces/<name>"""
import json
import sys
from math import comb, sqrt
from pathlib import Path
from statistics import median


def wilson(k, n, z=1.96):
    p, d = k / n, 1 + z * z / n
    m, h = (p + z * z / (2 * n)) / d, z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0, m - h), min(1, m + h)


def paired(a, b):
    """Exact McNemar test. Returns tasks only a passed, tasks only b passed, and the two-sided p value."""
    x, y = sum(i and not j for i, j in zip(a, b)), sum(j and not i for i, j in zip(a, b))
    n = x + y
    return x, y, min(1, 2 * sum(comb(n, i) for i in range(min(x, y) + 1)) / 2 ** n) if n else 1


def main(folder):
    rows = json.loads((Path(folder) / "scores.json").read_text())
    by = {}
    for r in rows:
        by.setdefault(r["condition"], {})[r["task"]] = r
    tasks = sorted(set.intersection(*(set(g) for g in by.values())))
    out = dict(tasks=len(tasks), groups={}, paired={})
    ok = {c: [bool(g[t]["success"]) for t in tasks] for c, g in by.items()}
    for c, g in by.items():
        rs = [g[t] for t in tasks]; valid = [r for r in rs if "cost" in r]
        over = [100 * (r["cost"] / r["limit"] - 1) for r in valid]; k = sum(ok[c]); lo, hi = wilson(k, len(tasks))
        out["groups"][c] = dict(passed=k, rate=round(k / len(tasks), 3), low=round(lo, 3), high=round(hi, 3), invalid=len(rs) - len(valid),
            broke_rules=sum(bool(r["broken"]) for r in valid), median_miss_pct=round(median([o for o in over if o > 0] or [0]), 1),
            within_5pct=sum(o <= 5 and not r["broken"] for o, r in zip(over, valid)), within_10pct=sum(o <= 10 and not r["broken"] for o, r in zip(over, valid)),
            extra_change=round(median([r["moved"] - r["smallest"] for r in valid if r["success"]] or [0]), 2),
            median_calls=median(r["calls"] for r in rs), no_calls=sum(r["calls"] == 0 for r in rs), median_seconds=median(r["seconds"] for r in rs),
            api_equivalent_usd=round(sum(r["api_equivalent_usd"] for r in rs), 2))
    for c in by:
        if c != "with":
            a, b, p = paired(ok["with"], ok[c]); out["paired"][f"with vs {c}"] = dict(only_with=a, only_other=b, p=p)
    (Path(folder) / "summary.json").write_text(json.dumps(out, indent=1)); print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
