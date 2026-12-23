"""Runs SWAP-TEST.md. Resumes. Add --dry to show the draw, --score to score only."""
import argparse, contextlib, io, json, os, random, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean, median
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
with contextlib.redirect_stdout(io.StringIO()):
    import swap_check as C

OUT = HERE / "traces/swap-pilot"
MODEL = "claude-sonnet-5-5"
PROC = dict(CAST="as-cast", WROUGHT="wrought", POWDER="made by powder processing", ANNEAL="annealed")
TEST = dict(C="compression", T="tension")
POOL = [p for p in C.pts if p["el"] is not None]
usd = lambda p: C.cost[p["key"]]["usd"]
def good(a, b):
    return dict(strength=b["ys"] >= .95 * a["ys"], stretch=b["el"] >= .9 * a["el"], cost=usd(b) <= .7 * usd(a))
def near(j, k):
    j, k = dict(j), dict(k)
    return all(abs(j.get(e, 0) - k.get(e, 0)) <= .02 for e in j | k)
def show(p):
    t = sum(C_ for _, C_ in p["key"])
    return " ".join(f"{s}{100 * n / t:.1f}" for s, n in p["key"])

rng = random.Random(20261223)
cases, seen, targets = [], set(), C.Counter()
drawn = sorted(C.swaps(True, False)[1], key=lambda x: (x[0]["group"], x[0]["key"]))
rng.shuffle(drawn)
for a, b, _ in drawn:
    if len(cases) == 10: break
    peers = [p for p in POOL if p["group"] == a["group"] and p["key"] != a["key"]]
    if any(near(a["key"], k) for k in seen) or targets[b["key"]] == 2 or len(peers) < 8: continue
    seen.add(a["key"]); targets[b["key"]] += 1
    right = [p for p in peers if all(good(a, p).values())]
    first = rng.choice(right)
    rest = [p for p in peers if p is not first]
    lst = [first, *rng.sample(rest, min(9, len(rest)))]
    rng.shuffle(lst)
    cases.append((a, lst))

def prompts(a, lst):
    p, t, ph = a["group"]
    phase = "a mixed or other" if ph == "other" else f"a single-phase {ph}"
    base = (f"Alloy A is {show(a)} (atomic %). It is {PROC.get(p, p)} with {phase} structure. In a room-temperature {TEST[t]} test it had "
            f"a yield strength of {a['ys']:.0f} MPa and an elongation of {a['el']:g}%.\n\n"
            "I want to replace it with an alloy whose raw metals cost at least 30% less per kg, with at least 95% of its yield strength and at least "
            f"90% of its elongation, for the same kind of processing, structure and test.\n\n")
    q1 = base + ("Name up to 5 alloys with measured results in published papers that you think meet this, best first. Keep any explanation short. End with one JSON code block, "
          'in atomic %:\n```json\n[{"composition": {"X": 50, "Y": 50}, "yield_strength_mpa": 0, "elongation_percent": 0}]\n```')
    q2 = ("Now a second question about the same alloy A and the same three limits. These alloys were all measured in the same kind of processing, structure and test (atomic %):\n\n"
          + "\n".join(f"{i}. {show(x)}" for i, x in enumerate(lst, 1)) +
          "\n\nPick the one that is most likely to meet all three limits. Also estimate the yield strength and elongation of every alloy in the list. Keep any explanation short. End with one JSON code block:\n"
          '```json\n{"pick": 1, "estimates": {"1": {"yield_strength_mpa": 0, "elongation_percent": 0}}}\n```')
    return q1, q2

def run(i):
    done = OUT / f"{i:02}.jsonl"
    if done.exists(): return
    cmd = ["claude", "-p", "--model", MODEL, "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers": {}}', "--system-prompt",
           "You are an expert in alloy design. Answer clearly.", "--setting-sources", "", "--no-chrome", "--no-session-persistence",
           "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "ANTHROPIC_API_KEY")}
    log = []
    with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryFile("w+") as err:
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True)
        try:
            for q in prompts(*cases[i]):
                log.append(dict(type="prompt", text=q))
                p.stdin.write(json.dumps(dict(type="user", message=dict(role="user", content=q))) + "\n"); p.stdin.flush()
                for line in p.stdout:
                    e = json.loads(line); log.append(e)
                    if e.get("subtype") == "init" and e["tools"]: raise RuntimeError(f"{i} had tools: {e['tools']}")
                    if e["type"] == "result": break
                if log[-1]["type"] != "result" or log[-1].get("is_error"):
                    err.seek(0); raise RuntimeError(f"{i} failed: {str(log[-1])[:300]} {err.read()[-300:]}")
        finally:
            p.stdin.close(); p.terminate(); p.wait()
    done.write_text("\n".join(map(json.dumps, log)))
    print("done", i, flush=True)

def block(text):
    return json.loads(re.findall(r"```json\s*(.*?)\s*```", text, re.S)[-1])

def score():
    out, errs, elerrs, usd_total, free = [], [], [], 0, C.Counter()
    for i, (a, lst) in enumerate(cases):
        res = [e for e in map(json.loads, (OUT / f"{i:02}.jsonl").read_text().splitlines()) if e["type"] == "result"]
        usd_total += res[-1]["total_cost_usd"]
        one, two = block(res[0]["result"]), block(res[1]["result"])
        pick = lst[int(two["pick"]) - 1]; g = good(a, pick)
        cheap = min(lst, key=usd)
        for k, v in two["estimates"].items():
            x = lst[int(k) - 1]
            errs.append(abs(v["yield_strength_mpa"] / x["ys"] - 1) * 100)
            elerrs.append((v["elongation_percent"], x["el"]))
        names = []
        for s in one:
            tot = sum(s["composition"].values())
            m = [x for x in POOL if x["group"] == a["group"] and all(abs(100 * s["composition"].get(e, 0) / tot - 100 * dict(x["key"]).get(e, 0)) <= 2 for e in set(s["composition"]) | set(dict(x["key"])))]
            v = "not in dataset" if not m else "right" if any(all(good(a, x).values()) for x in m) else "wrong"
            free[v] += 1; names.append((" ".join(f"{e}{n:g}" for e, n in s["composition"].items()), v))
        out.append(dict(alloy=show(a), group=a["group"], ys=a["ys"], el=a["el"], usd=usd(a), pick=show(pick), pick_ys=pick["ys"], pick_el=pick["el"], pick_usd=usd(pick), right=all(g.values()),
                        fails=[k for k, v in g.items() if not v], chance=mean(all(good(a, x).values()) for x in lst), listed=len(lst), cheapest_right=all(good(a, cheap).values()), open=names))
        print(i, "RIGHT" if out[-1]["right"] else "wrong " + ",".join(out[-1]["fails"]), "|", out[-1]["alloy"], f"{a['ys']:.0f}MPa {a['el']}% ${usd(a)} ->", out[-1]["pick"], f"{pick['ys']:.0f}MPa {pick['el']}% ${usd(pick)} | chance {out[-1]['chance']:.2f} of {len(lst)}")
        print("    open:", names)
    (OUT / "scores.json").write_text(json.dumps(out, indent=1))
    print("right", sum(x["right"] for x in out), "of", len(out), "| random pick expects", round(sum(x["chance"] for x in out), 1), "| always cheapest", sum(x["cheapest_right"] for x in out))
    print("failed limits", C.Counter(f for x in out for f in x["fails"]))
    print("strength estimates", len(errs), "median error %", round(median(errs), 1), "| stretch median gap, points", round(median(abs(x - y) for x, y in elerrs), 1))
    print("open suggestions", dict(free), "| API-equivalent $", round(usd_total, 2))

if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--dry", action="store_true"); args.add_argument("--score", action="store_true")
    args = args.parse_args()
    if args.dry:
        for a, l in cases: print(a["group"], show(a), a["ys"], a["el"], usd(a), "| list", len(l), "right", sum(all(good(a, x).values()) for x in l))
        print("\n---\n".join(prompts(*cases[0]))); sys.exit()
    OUT.mkdir(parents=True, exist_ok=True)
    if not args.score:
        with ThreadPoolExecutor(4) as ex: list(ex.map(run, range(len(cases))))
    score()
