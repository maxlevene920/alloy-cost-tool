"""Feasibility check: can the tool price measured alloys, and do cheaper alloys of similar strength exist?

Fair pair = same processing, test type and crystal structure, both near 25 C.
"""
import csv, random, re, statistics as st, sys
from collections import Counter, defaultdict
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tool"))
import sourcing as T
T.need_trade_data()

P = "PROPERTY: "
def num(x):
    try: return float(x)
    except ValueError: return None

rows = []
for r in csv.DictReader(open(ROOT / "data/mpea/MPEA_dataset.csv", encoding="utf-8-sig")):
    comp = defaultdict(float)
    for s, n in re.findall(r"([A-Z][a-z]?)([\d.]*)", r["FORMULA"]): comp[s] += float(n or 1)
    t = num(r[P + "Test temperature ($^\\circ$C)"])
    total = sum(comp.values())
    rows.append(dict(formula=r["FORMULA"], comp=dict(comp), key=tuple(sorted((s, round(n / total, 3)) for s, n in comp.items())),
        ys=num(r[P + "YS (MPa)"]), t=t, test=r[P + "Type of test"], proc=r[P + "Processing method"], phase=r[P + "BCC/FCC/other"],
        el=num(r[P + "Elongation (%)"]), ref=r["IDENTIFIER: Reference ID"]))
print("rows", len(rows), "| unique alloys", len({r["key"] for r in rows}))
missing, china = Counter(), 0
cost = {}
for k, r in {r["key"]: r for r in rows}.items():
    bad = [s for s in r["comp"] if s not in T.metals()]
    if bad: missing.update(f"{s} (not in tool)" for s in bad); continue
    full = T.evaluate(r["comp"], "atomic"); no_cn = T.evaluate(r["comp"], "atomic", exclude_countries=["CHN"])
    if not full["complete"]: missing.update(e["symbol"] for e in full["elements"] if e["usd_per_kg"] is None); continue
    cn = 0.0
    for e in full["elements"]:
        a = next(x for x in no_cn["elements"] if x["symbol"] == e["symbol"])["allowed_share_of_all_imports_pct"]
        cn = max(cn, 100 - a if a is not None else 0)
    china += no_cn["complete"]
    cost[k] = dict(usd=full["raw_material_usd_per_kg"], parts={e["symbol"]: e["cost_usd_per_kg_alloy"] for e in full["elements"]},
                   cn=cn, market=[e["symbol"] for e in full["elements"] if e["price_type"].startswith("market")])
print("priced alloys", len(cost), "| also priced without China", china)
print("metals that block a price:", missing.most_common())
use = [r for r in rows if r["ys"] and r["t"] is not None and 15 <= r["t"] <= 35 and r["test"] in "CT" and r["test"] and r["proc"] and r["phase"]]
print("room-temperature strength rows with full test details", len(use), "| alloys", len({r["key"] for r in use}))
use = [r for r in use if r["key"] in cost]
print("...and priced: rows", len(use), "| alloys", len({r["key"] for r in use}), "| with elongation", len({r["key"] for r in use if r["el"] is not None}))
g = defaultdict(list)
for r in use: g[r["key"], r["proc"], r["test"], r["phase"]].append(r)
spread = [(max(x["ys"] for x in v) / min(x["ys"] for x in v) - 1) * 100 for v in g.values() if len(v) > 1 and len({x["ref"] for x in v}) > 1]
print("same alloy, same process, different papers:", len(spread), "cases, median strength spread %", round(st.median(spread), 1) if spread else None)
pts = [dict(key=k, group=(p, t, ph), formula=v[0]["formula"], ys=st.median(x["ys"] for x in v),
            el=st.median(e) if (e := [x["el"] for x in v if x["el"] is not None]) else None, refs={x["ref"] for x in v}) for (k, p, t, ph), v in g.items()]
print("group sizes", Counter(p["group"] for p in pts).most_common(12))
random.seed(1)
def robust(a, b, err, n=500):
    syms = set(a) | set(b); ok = 0
    for _ in range(n):
        f = {s: random.uniform(1 - err, 1 + err) for s in syms}
        ok += sum(b[s] * f[s] for s in b) < sum(a[s] * f[s] for s in a)
    return ok / n
def swaps(need_el, same_paper):
    out = []
    pool = [p for p in pts if not need_el or p["el"] is not None]
    n = 0
    for a in pool:
        peers = [b for b in pool if b["group"] == a["group"] and b["key"] != a["key"] and (not same_paper or a["refs"] & b["refs"])]
        n += bool(peers)
        c = [b for b in peers if b["ys"] >= .95 * a["ys"] and (not need_el or b["el"] >= .9 * a["el"])
             and cost[b["key"]]["usd"] <= .7 * cost[a["key"]]["usd"]]
        if c:
            b = min(c, key=lambda b: cost[b["key"]]["usd"])
            out.append((a, b, robust(cost[a["key"]]["parts"], cost[b["key"]]["parts"], .3)))
    return n, out
for need_el in (False, True):
    for same in (False, True):
        n, out = swaps(need_el, same)
        print(f"\n30%+ cheaper, 95%+ strength{', 90%+ stretch' if need_el else ''}{', same paper' if same else ''}: {len(out)} of {n}; hold in >=95% of runs with prices +-30%: {sum(r >= .95 for *_, r in out)}")
        if need_el:
            for a, b, r in sorted(out, key=lambda x: -x[0]["ys"])[:10]:
                ca, cb = cost[a["key"]], cost[b["key"]]
                print(f"  {a['group']} {a['formula']} {a['ys']:.0f}MPa {a['el']}% ${ca['usd']} China<={ca['cn']:.0f}% -> {b['formula']} {b['ys']:.0f}MPa {b['el']}% ${cb['usd']} China<={cb['cn']:.0f}% r={r:.2f}")

print("\n--- How far to trust the swaps ---")
print("alloys priced if Nb and V had prices:", sum(all(s in T.metals() for s in k_) for k_ in ({s for s, _ in r["key"]} for r in {r["key"]: r for r in rows}.values())), "of 629")
for need_el in (False, True):
    n, out = swaps(need_el, False)
    print("stretch checked" if need_el else "strength only", "| alloys with a swap", len(out), "| different replacement alloys", len({b["key"] for _, b, _ in out}),
          "| most used", Counter(b["formula"] for _, b, _ in out).most_common(4))
    print("  metal removed that saves most:", Counter(max(cost[a["key"]]["parts"], key=lambda s: cost[a["key"]]["parts"][s] - cost[b["key"]]["parts"].get(s, 0)) for a, b, _ in out).most_common(6))
    pool = [p for p in pts if not need_el or p["el"] is not None]
    for need in (1.0, 1.37):
        ok = sum(any(b["group"] == a["group"] and b["ys"] >= need * a["ys"] and (not need_el or b["el"] >= .9 * a["el"])
                     and cost[b["key"]]["usd"] <= .7 * cost[a["key"]]["usd"] for b in pool) for a in pool)
        print(f"  replacement at least {need}x as strong: {ok} of {len(pool)}")
for cut in (.7, .8, .9):
    pool = pts; pairs = {(a["key"], a["group"]) for a in pool for b in pool if a["group"] == b["group"] and a["refs"] & b["refs"] and a["key"] != b["key"]
        and b["ys"] >= .95 * a["ys"] and cost[b["key"]]["usd"] <= cut * cost[a["key"]]["usd"]}
    print(f"same paper, {round((1-cut)*100)}%+ cheaper, 95%+ strength: {len(pairs)}")
