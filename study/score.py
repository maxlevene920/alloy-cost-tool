"""Score traces from run.py against our price data. Run: python score.py traces/<name>"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tool"))
from sourcing import evaluate, metals, need_trade_data  # noqa: E402

FLOOR = 5.0
STUDY = json.loads((HERE / "tasks.json").read_text())
TASKS = {t["id"]: {"rule": STUDY["rule"], **t} for t in STUDY["tasks"]}


def percent(alloy):
    total = sum(alloy.values())
    return {s: 100 * n / total for s, n in alloy.items()}


def truth(task, alloy):
    return evaluate(alloy, "atomic", task["build"], ["CN"])


def judged_cost(task, r):
    """Rule "import" (pilot 1): import prices only. Rule "both": the higher of the import and USGS totals."""
    a = r["raw_material_usd_per_kg"]
    return a if task.get("rule", "import") == "import" else max(a, r["cost_at_usgs_prices_usd_per_kg"] or a)


def smallest_change(task):
    """Exact optimum. Cost <= limit is linear in atomic amounts: sum x * M * (price - limit) <= 0.

    One limit: move atoms from the element with the largest term to the smallest, down to the floor.
    Two limits: the optimum is the largest answer over all weighted mixes of the two (linear programming duality).
    Returns the change and the alloy for the hardest mix. That alloy can miss one limit slightly if both are tight.
    """
    elements = truth(task, percent(task["alloy"]))["elements"]
    price = {e["symbol"]: e["usd_per_kg"] for e in elements}
    if task.get("rule", "import") == "import":
        return _one_limit(task, price)
    usgs = {e["symbol"]: e["usgs_usd_per_kg"] or e["usd_per_kg"] for e in elements}
    return max((_one_limit(task, {s: price[s] * w + usgs[s] * (1 - w) for s in price}) for w in (i / 500 for i in range(501))),
               key=lambda r: r[0])


def _one_limit(task, price):
    x = percent(task["alloy"])
    c = {s: float(metals()[s]["atomic_weight"]) * (price[s] - task["limit"]) for s in x}
    to = min(c, key=c.get)
    excess, moved = sum(x[s] * c[s] for s in x), 0.0
    for s in sorted(c, key=c.get, reverse=True):
        if excess <= 0 or s == to:
            break
        step = min(x[s] - FLOOR, excess / (c[s] - c[to]))
        x[s] -= step; x[to] += step; moved += step
        excess -= step * (c[s] - c[to])
    if excess > 1e-6:
        raise ValueError(f"{task['id']} has no valid answer")
    return moved, x


def parse(text):
    blocks = re.findall(r"```json\s*(\{.*?\})\s*```", text or "", re.S)
    return json.loads(blocks[-1])


def score(task, answer):
    """Failures that break a rule are listed in 'broken'."""
    start = percent(task["alloy"])
    x = {s: float(n) for s, n in answer["atomic_percent"].items()}
    broken = []
    if set(x) != set(start):
        broken.append("elements changed")
    if abs(sum(x.values()) - 100) > .5:
        broken.append(f"total is {sum(x.values()):g}%")
    if min(x.values()) < FLOOR - 1e-6:
        broken.append("element below 5%")
    r = truth(task, x)
    if round(float(answer["estimated_usd_per_kg"]), 2) > task["limit"]:
        broken.append("agent says its answer misses the limit")
    cost = judged_cost(task, r)
    p = percent(x)
    moved = sum(abs(p.get(s, 0) - start.get(s, 0)) for s in p | start) / 2
    # The agent's own prices with correct arithmetic: separates bad prices from bad arithmetic.
    own = {s: float(v) for s, v in answer["prices_usd_per_kg"].items() if s in x}
    own_cost = evaluate(x, "atomic", task["build"], ["CN"], own_prices=own)["raw_material_usd_per_kg"] if set(own) == set(x) else None
    return dict(cost=cost, import_cost=r["raw_material_usd_per_kg"], usgs_cost=r["cost_at_usgs_prices_usd_per_kg"],
                meets_limit=cost <= task["limit"], broken=broken,
                success=cost <= task["limit"] and not broken, moved=round(moved, 2),
                smallest=round(smallest_change(task)[0], 2), claimed=answer["estimated_usd_per_kg"], own_cost=own_cost,
                final=x, own_prices=own, true_prices={e["symbol"]: e["usd_per_kg"] for e in r["elements"]},
                usgs_prices={e["symbol"]: e["usgs_usd_per_kg"] for e in r["elements"]})


def read(path):
    """One agent trace: calls, thinking, answer, and usage."""
    out = dict(calls=[], answer=None, result={}, tools=None, model=None)
    pending = {}
    for line in open(path):
        row = json.loads(line); e = row["event"]
        if e["type"] == "system" and e.get("subtype") == "init":
            out.update(tools=e["tools"], model=e["model"])
        if e["type"] in ("assistant", "user") and isinstance(e["message"]["content"], list):
            for b in e["message"]["content"]:
                if b["type"] == "tool_use":
                    pending[b["id"]] = dict(tool=b["name"].split("__")[-1], input=b["input"], sent=row["t"])
                    out["calls"].append(pending[b["id"]])
                elif b["type"] == "tool_result":
                    c = b["content"]
                    pending[b["tool_use_id"]].update(received=row["t"], error=bool(b.get("is_error")),
                        output=c if isinstance(c, str) else "".join(p.get("text", "") for p in c))
        if e["type"] == "result":
            out["result"] = e
    return out


def tool_log_matches(trace, path):
    """The agent's trace and the tool's own log must show the same calls and outputs."""
    log = [json.loads(line) for line in open(path)] if path.exists() else []
    if len(log) != len(trace["calls"]):
        return False
    for a, b in zip(trace["calls"], log):
        if a["tool"] != b["tool"] or a["error"] != ("error" in b):
            return False
        if not a["error"]:
            got = json.loads(a["output"])
            if (got["results"] if a["tool"] == "compare_alloys" else got) != b["output"]:
                return False
    return True


def markdown(name, task, trace, s, path):
    out = [f"# {name}", "", f"Model {trace['model']}. Tools: {', '.join(trace['tools']) or 'none'}.", ""]
    for line in open(path):
        row = json.loads(line); e = row["event"]
        if row.get("kind") == "prompt":
            out += [f"## {row['t']:.1f} s · Prompt", "", e["text"], ""]
        if e["type"] not in ("assistant", "user") or not isinstance(e["message"]["content"], list):
            continue
        for b in e["message"]["content"]:
            if b["type"] == "text":
                out += [f"## {row['t']:.1f} s · Agent", "", b["text"], ""]
            elif b["type"] == "thinking":
                out += [f"## {row['t']:.1f} s · Thinking", "", b["thinking"] or "(text not provided by the model service)", ""]
            elif b["type"] == "tool_use":
                out += [f"## {row['t']:.1f} s · Calls {b['name'].split('__')[-1]}", "", "```json", json.dumps(b["input"], indent=1), "```", ""]
            elif b["type"] == "tool_result":
                c = b["content"]; text = c if isinstance(c, str) else "".join(p.get("text", "") for p in c)
                try: text = json.dumps(json.loads(text), indent=1)
                except ValueError: pass
                out += [f"## {row['t']:.1f} s · Tool result", "", "```json", text, "```", ""]
    out += ["## Score", "", "```json", json.dumps(s, indent=1), "```", ""]
    path.with_name(path.name.replace(".trace.jsonl", ".md")).write_text("\n".join(out))


def main(folder):
    need_trade_data()
    folder, rows = Path(folder), []
    study = json.loads((folder / "tasks.json").read_text())     # Score with the tasks and rule that the agents saw.
    tasks = {t["id"]: {"rule": study.get("rule", "import"), **t} for t in study["tasks"]}
    for path in sorted(folder.glob("*.trace.jsonl")):
        name = path.name.removesuffix(".trace.jsonl")
        task_id, condition = name.rsplit("_", 1)
        task, trace = tasks[task_id], read(path)
        try:
            s = score(task, parse(trace["result"].get("result")))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            s = dict(success=False, invalid=f"{type(error).__name__}: {error}")
        r = trace["result"]
        s = dict(task=task_id, condition=condition, limit=task["limit"], **s, calls=len(trace["calls"]),
                 seconds=round(r.get("duration_ms", 0) / 1000), output_tokens=r.get("usage", {}).get("output_tokens"),
                 api_equivalent_usd=round(r.get("total_cost_usd", 0), 4),
                 logs_match=tool_log_matches(trace, folder / f"{name}.tool.jsonl") if condition == "with" else None, tools=trace["tools"])
        markdown(name, task, trace, s, path)
        rows.append(s)
    (folder / "scores.json").write_text(json.dumps(rows, indent=1))
    print("task            data     success   cost /  limit  claimed  own-price cost   moved / smallest  calls  sec  logs")
    for s in rows:
        if "invalid" in s:
            print(f"{s['task']:15} {s['condition']:8} INVALID {s['invalid']}"); continue
        own = "-" if s["own_cost"] is None else f"{s['own_cost']:.2f}"
        print(f"{s['task']:15} {s['condition']:8} {str(s['success']):7} {s['cost']:7.2f} / {s['limit']:6.2f}  {s['claimed']:7.2f}  {own:>10}  "
              f"{s['moved']:10.2f} / {s['smallest']:5.2f}  {s['calls']:7}  {s['seconds']:4}  {s['logs_match']} {'; '.join(s['broken'])}")
    for c in sorted({s["condition"] for s in rows}):
        g = [s for s in rows if s["condition"] == c]
        print(f"{c}: {sum(s['success'] for s in g)} of {len(g)} succeed; API-equivalent ${sum(s['api_equivalent_usd'] for s in g):.2f}")


if __name__ == "__main__":
    main(sys.argv[1])
