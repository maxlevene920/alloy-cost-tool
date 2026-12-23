"""Run each task under each condition, one fresh agent each, and trace everything.

Conditions: without (no tools), with (our tool), search (web search and page reading). Default: without with.

Run: python run.py <name> [condition ...] [--tasks file] [--jobs n]   Run it again to resume.

   Uses the Claude login on this computer. Traces go to traces/<name>.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from score import HERE, main, need_trade_data, percent, smallest_change

MODEL = "claude-sonnet-5-5"
TOOL = HERE.parent / "tool"
TOOLS = {"without": [], "with": ["mcp__alloy-sourcing__evaluate_alloy", "mcp__alloy-sourcing__compare_alloys"],
         "search": ["WebSearch", "WebFetch"]}


def prompt(task, study):
    start = ", ".join(f"{s} {n:.4g}" for s, n in percent(task["alloy"]).items())
    return study["template"].format(start=start, **{k: task[k] for k in ("country", "limit")})


def run(task, condition, folder, study):
    name = f"{task['id']}_{condition}"
    done = folder / f"{name}.trace.jsonl"
    if done.exists():
        return
    path = folder / f"{name}.partial"       # Renamed when the run is complete, so a stopped run starts again.
    (folder / f"{name}.tool.jsonl").unlink(missing_ok=True)
    allowed = TOOLS[condition]
    servers = {} if condition != "with" else {"alloy-sourcing": {
        "command": str(TOOL / ".venv/bin/python"), "args": [str(TOOL / "server.py")],
        "env": {"ALLOY_TRACE": str(folder / f"{name}.tool.jsonl"), "ALLOY_TRACE_RUN": name}}}
    cmd = ["claude", "-p", "--model", MODEL, "--tools", ",".join(allowed) if condition == "search" else "", "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": servers}),
           "--system-prompt", study["system_prompt"], "--setting-sources", "", "--no-chrome", "--no-session-persistence",
           "--output-format", "stream-json", "--verbose"] + (["--allowedTools", *allowed] if allowed else [])
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "ANTHROPIC_API_KEY")}
    start, seq = time.monotonic(), 0
    with tempfile.TemporaryDirectory() as cwd, open(path, "w") as out, open(folder / f"{name}.err", "w+") as err:
        def log(event, kind="event"):
            nonlocal seq
            out.write(json.dumps(dict(run=name, seq=seq, time=datetime.now(timezone.utc).isoformat(),
                                      t=round(time.monotonic() - start, 3), kind=kind, event=event)) + "\n")
            out.flush(); seq += 1
        log(dict(type="prompt", text=prompt(task, study), system=study["system_prompt"], condition=condition, model=MODEL), "prompt")
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True)
        p.stdin.write(prompt(task, study)); p.stdin.close()
        tools, last = None, None
        for line in p.stdout:
            event = json.loads(line); log(event)
            if event["type"] == "system" and event.get("subtype") == "init":
                tools = event["tools"]
                if sorted(tools) != sorted(allowed):
                    p.kill()
                    raise RuntimeError(f"{name} had the wrong tools: {tools}")
            last = event
        code = p.wait(timeout=60)
        err.seek(0); message = err.read()
    if code or not last or last["type"] != "result" or last.get("is_error"):
        raise RuntimeError(f"{name} failed, exit {code}: {message[-500:]} {str(last)[:500]}")
    if sorted(tools) != sorted(allowed):
        raise RuntimeError(f"{name} had the wrong tools: {tools}")
    path.rename(done)
    if not message:
        (folder / f"{name}.err").unlink()
    print(name, "done", round(time.monotonic() - start), "s", flush=True)


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("name"); a.add_argument("conditions", nargs="*"); a.add_argument("--tasks", default="tasks.json"); a.add_argument("--jobs", type=int, default=1)
    a = a.parse_args()
    folder, conditions = HERE / "traces" / a.name, a.conditions or ["without", "with"]
    if set(conditions) - set(TOOLS):
        raise SystemExit(f"Conditions: {', '.join(TOOLS)}")
    need_trade_data()
    text = (HERE / a.tasks).read_text(); study = json.loads(text)
    if any("limit" not in t for t in study["tasks"]):
        raise SystemExit("These tasks have no cost limits. Run make_tasks.py and use tasks-new.json.")
    folder.mkdir(parents=True, exist_ok=True)
    kept = folder / "tasks.json"
    if kept.exists() and json.loads(kept.read_text()) != study:
        raise SystemExit("This name was used with different tasks. Choose a new name.")
    kept.write_text(text)
    todo = []
    for i, t in enumerate(study["tasks"]):
        smallest_change({"rule": study["rule"], **t})       # Stops if a task has no valid answer.
        k = i % len(conditions)                             # Rotate the order, so no condition always goes first.
        todo += [(t, c) for c in conditions[k:] + conditions[:k]]
    with ThreadPoolExecutor(a.jobs) as pool:
        jobs = [pool.submit(run, t, c, folder, study) for t, c in todo]
        try:
            for j in as_completed(jobs):
                j.result()
        except Exception as error:
            print(f"Error: {error}", flush=True)
            pool.shutdown(cancel_futures=True)              # A usage limit fails every run, so stop at the first error.
            raise SystemExit(f"Stopped: {error}\nRun the same command to resume.")
    main(folder)
