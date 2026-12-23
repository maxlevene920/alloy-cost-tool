"""Do agents without our tool already know China's share of metal imports?

14 sessions: no data, 2 countries x 2 repeats, all metals at once. Web search, 10 random metal and country pairs.
Scored against our own data for now. Rule, fixed before the run: if either group is within 10 points on average, our tool adds little.
Run: ../tool/.venv/bin/python sourcing_pilot.py        Resumes. Add --dry to list the sessions, or --score to score only.
"""
import argparse
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tool"))
from sourcing import evaluate, metals, need_trade_data  # noqa: E402

OUT = HERE / "traces/sourcing-pilot"
MODEL = "claude-sonnet-5-5"
COUNTRIES = {"USA": "the United States", "DEU": "Germany"}
CATEGORY = {s: (m["trade_category"], m["hs_code"]) for s, m in metals().items() if m["hs_code"]}
PROMPT = """For each metal below, what percent of the 2025 imports into {country} came from China?

Count by weight. Count by country of origin: where the metal was made, not a country that it only passed through. China means mainland China. Each metal has its customs category and HS code.

{metals}

Give your best estimate for every metal, even if you are not sure. Keep any explanation short. Then end with one JSON code block in this form, with a number from 0 to 100 for each metal and your confidence (high, medium, or low):
```json
{{"X": {{"china_percent": 0, "confidence": "low"}}}}
```"""


def key(symbol, build):
    e = evaluate({symbol: 1}, "atomic", build, ["CN"])["elements"][0]
    return 100 - (e["allowed_share_of_all_imports_pct"] or 0)


pairs = [(s, c) for c in COUNTRIES for s in sorted(CATEGORY)]
sessions = [(f"nodata-{c}-{n}", "nodata", c, sorted(CATEGORY)) for c in COUNTRIES for n in (1, 2)]
sessions += [(f"search-{c}-{s}", "search", c, [s]) for s, c in random.Random(20261223).sample(pairs, 10)]


def run(session):
    name, group, build, symbols = session
    done = OUT / f"{name}.jsonl"
    if done.exists():
        return
    allowed = ["WebSearch", "WebFetch"] if group == "search" else []
    text = PROMPT.format(country=COUNTRIES[build], metals="\n".join(f"- {s}: {CATEGORY[s][0]} (HS {CATEGORY[s][1]})" for s in symbols))
    cmd = ["claude", "-p", "--model", MODEL, "--tools", ",".join(allowed), "--strict-mcp-config", "--mcp-config", '{"mcpServers": {}}',
           "--system-prompt", "You are an expert in metal supply chains. Answer clearly.", "--setting-sources", "", "--no-chrome",
           "--no-session-persistence", "--output-format", "stream-json", "--verbose"] + (["--allowedTools", *allowed] if allowed else [])
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "ANTHROPIC_API_KEY")}
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run(cmd, input=text, cwd=cwd, env=env, capture_output=True, text=True, timeout=400)
    events = [json.loads(line) for line in p.stdout.splitlines() if line.strip()]
    if p.returncode or not events or events[-1].get("type") != "result" or events[-1].get("is_error"):
        raise RuntimeError(f"{name} failed: {p.stderr[-300:]} {p.stdout[-300:]}")
    tools = next(e["tools"] for e in events if e.get("subtype") == "init")
    if sorted(tools) != sorted(allowed):
        raise RuntimeError(f"{name} had the wrong tools: {tools}")
    done.write_text("\n".join(json.dumps(e) for e in [dict(type="prompt", text=text), *events]))
    print(name, round(time.monotonic() - start), "s", flush=True)


def score():
    rows, usd = [], 0
    for name, group, build, symbols in sessions:
        events = [json.loads(line) for line in (OUT / f"{name}.jsonl").read_text().splitlines()]
        usd += events[-1]["total_cost_usd"]
        calls = sum(c.get("type") == "tool_use" for e in events if e["type"] == "assistant" for c in e["message"]["content"])
        blocks = re.findall(r"```json\s*(\{.*\})\s*```", events[-1]["result"], re.S)
        answer = json.loads(blocks[-1]) if blocks else {}
        for s in symbols:
            k, a = key(s, build), answer.get(s)
            value = float(a["china_percent"]) if a else None
            gap = abs(value - k) if a else max(k, 100 - k)
            rows.append(dict(session=name, group=group, build=build, metal=s, key=round(k, 1), answer=value, confidence=a and a["confidence"], gap=round(gap, 1), calls=calls))
    (OUT / "scores.json").write_text(json.dumps(rows, indent=1))
    for c in COUNTRIES:
        print(c, "metal: ours | no data | search")
        for s in sorted(CATEGORY):
            r = [x for x in rows if x["metal"] == s and x["build"] == c]
            print(f"  {s:3}{key(s, c):6.0f} |", *(x["answer"] for x in r if x["group"] == "nodata"), "|", *(f"{x['answer']} ({x['calls']} calls)" for x in r if x["group"] == "search"))
    for g in ("nodata", "search"):
        r = [x for x in rows if x["group"] == g]
        chosen = {(x["metal"], x["build"]) for x in rows if x["group"] == "search"}
        print(g, len(r), "answers, average gap", round(mean(x["gap"] for x in r), 1), "median", round(median(x["gap"] for x in r), 1),
              "| within 10:", sum(x["gap"] <= 10 for x in r),
              "| average when China is above 0:", round(mean(x["gap"] for x in r if x["key"] >= 1), 1), "| when 0:", round(mean([x["gap"] for x in r if x["key"] < 1] or [0]), 1),
              "| same 10 pairs:", round(mean(x["gap"] for x in r if (x["metal"], x["build"]) in chosen), 1),
              "| by country:", {c: round(mean([x["gap"] for x in r if x["build"] == c] or [0]), 1) for c in COUNTRIES},
              "| by confidence:", {q: (len(v), round(mean(v), 1)) for q in ("high", "medium", "low") if (v := [x["gap"] for x in r if x["confidence"] == q])})
    print("API-equivalent $", round(usd, 2))


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--dry", action="store_true"); args.add_argument("--score", action="store_true")
    args = args.parse_args()
    if args.dry:
        print(*(name for name, *_ in sessions), sep="\n"); sys.exit()
    need_trade_data()
    OUT.mkdir(parents=True, exist_ok=True)
    if not args.score:
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(run, sessions))
    score()
