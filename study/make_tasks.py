"""How tasks-60.json was made, by rule, before any agent runs. Run: ../tool/.venv/bin/python make_tasks.py

Writes tasks-new.json, with the cost limits. tasks-60.json leaves them out, because they come from trade data.

Alloys: published alloys with 4 or more elements, each 5 at% or more, and a full price. One per set of elements first,
then the same sets in other countries. Skips a case where the import price without China is more than 2 times from USGS,
because the prompt and the tool would then disagree on which price to use.
Limits: 25%, 50%, or 75% of the way from the starting cost down to the lowest cost the rules allow.
"""
import csv
import json
import random
import re

from score import FLOOR, HERE, STUDY, judged_cost, need_trade_data, percent, smallest_change, truth

need_trade_data()

N, SEED = 60, 20261222
COUNTRIES = {"USA": "the United States", "DEU": "Germany", "JPN": "Japan", "KOR": "South Korea"}
rng = random.Random(SEED)


def usable(alloy, build):
    try:
        r = truth(dict(build=build), alloy)
    except ValueError:
        return None
    if not r["complete"] or not r["cost_at_usgs_prices_usd_per_kg"]:
        return None
    for e in r["elements"]:
        if e["price_type"] == "allowed import sources" and e["usgs_usd_per_kg"] and not .5 <= e["usd_per_kg"] / e["usgs_usd_per_kg"] <= 2:
            return None
    return r


def lowest(alloy, build):
    """Lowest judged cost with every element at the floor except one."""
    k = len(alloy)
    return min(judged_cost(dict(rule="both"), truth(dict(build=build), {s: 100 - FLOOR * (k - 1) if s == top else FLOOR for s in alloy})) for top in alloy)


sets = {}
for row in csv.DictReader(open(HERE.parent / "data/mpea/MPEA_dataset.csv")):
    parts = [re.match(r"([A-Z][a-z]?)([\d.]*)$", p) for p in row["FORMULA"].split()]
    alloy = {m[1]: float(m[2] or 1) for m in parts}
    if len(alloy) >= 4 and min(percent(alloy).values()) >= FLOOR:
        sets.setdefault(tuple(sorted(alloy)), {})[row["FORMULA"]] = alloy

pool = {}
for key in sorted(sets):
    names = sorted(sets[key]); rng.shuffle(names)
    options = [(n, b) for b in COUNTRIES for n in names if usable(sets[key][n], b)]
    if options:
        rng.shuffle(options); pool[key] = options
keys = list(pool); rng.shuffle(keys)
tasks, used = [], set()
while len(tasks) < N:
    before = len(tasks)
    for key in keys:
        choice = next((o for o in pool[key] if (key, o[1]) not in used), None)
        if not choice or len(tasks) == N:
            continue
        name, build = choice; used.add((key, build)); alloy = sets[key][name]
        start = judged_cost(dict(rule="both"), usable(alloy, build)); low = lowest(alloy, build)
        limit = start - rng.choice((.25, .5, .75)) * (start - low)
        limit = round(limit, 1 if limit < 100 else 0 if limit < 1000 else -1)
        task = dict(id=f"{len(tasks) + 1:02}-{''.join(key)}-{build}", build=build, country=COUNTRIES[build], limit=limit, alloy=alloy)
        if smallest_change({"rule": "both", **task})[0] < 1:
            continue
        tasks.append(task)
    if len(tasks) == before:
        raise SystemExit(f"Only {len(tasks)} tasks fit the rules")

(HERE / "tasks-new.json").write_text(json.dumps({**STUDY, "tasks": tasks}, indent=1))
print(len(sets), "element sets,", len(pool), "usable,", len({t["id"].split("-")[1] for t in tasks}), "used")
