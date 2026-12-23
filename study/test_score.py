"""Run: ../tool/.venv/bin/python -m unittest"""
import itertools
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from score import TASKS, judged_cost, parse, percent, score, smallest_change, truth
import sourcing
from sourcing import DATA


class NoTradeDataNeeded(unittest.TestCase):
    def test_parse_takes_the_last_block(self):
        self.assertEqual(parse('```json\n{"a": 1}\n```\n```json\n{"a": {"b": 2}}\n```'), {"a": {"b": 2}})
        with self.assertRaises(IndexError):
            parse("no answer")

    def test_scorer_at_usgs_prices(self):
        t = dict(id="t", alloy=dict(Co=1, Cr=1, Ni=1), build="USA", limit=20, rule="both")
        with patch.object(sourcing, "trade", dict):
            moved, x = smallest_change(t)
            ok = dict(atomic_percent=x, estimated_usd_per_kg=20, prices_usd_per_kg={s: 1 for s in x})
            self.assertTrue(score(t, ok)["success"])
            self.assertAlmostEqual(score(t, ok)["moved"], moved, 1)
            self.assertFalse(score(t, {**ok, "atomic_percent": percent(t["alloy"])})["success"])
            self.assertFalse(score(t, {**ok, "estimated_usd_per_kg": 21})["success"])

    def test_both_totals_must_meet_the_limit(self):
        # Made-up trade data: cobalt at $24 per kg, below its USGS price.
        fake = {("USA", "810520"): {2025: [dict(iso3="CAN", iso2="CA", country="Canada", net_kg="10", value_usd="240", weight_estimated="0")]}}
        t = dict(id="t", alloy=dict(Co=1, Cr=1, Ni=1), build="USA", limit=20, rule="both")
        a = dict(atomic_percent=percent(t["alloy"]), estimated_usd_per_kg=20, prices_usd_per_kg={s: 1 for s in t["alloy"]})
        with patch.object(sourcing, "trade", lambda: fake):
            self.assertFalse(score(t, a)["success"])
            self.assertTrue(score({**t, "rule": "import"}, a)["success"])


class Scripts(unittest.TestCase):
    def test_no_ai_session_without_trade_data_or_with_a_wrong_flag(self):
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as d:
            fake, called = Path(d, "claude"), Path(d, "called")
            fake.write_text(f"#!/bin/sh\ntouch '{called}'\nexit 1\n"); fake.chmod(0o755)
            shutil.copytree(here, Path(d, "study"), ignore=shutil.ignore_patterns("traces"))
            shutil.copytree(here.parent / "tool", Path(d, "tool"), ignore=shutil.ignore_patterns(".venv", "trade.csv", "raw"))
            shutil.copytree(here.parent / "data", Path(d, "data"))
            env = {**os.environ, "PATH": d + os.pathsep + os.environ["PATH"]}
            for args in (["sourcing_pilot.py"], ["sourcing_pilot.py", "--nope"], ["swap_pilot.py"], ["swap_pilot.py", "--nope"], ["run.py", "x"], ["make_tasks.py"]):
                p = subprocess.run([sys.executable, *args], cwd=Path(d, "study"), env=env, capture_output=True, text=True)
                self.assertNotEqual(p.returncode, 0, args)
                self.assertRegex(p.stderr, "fetch_trade|unrecognized", args)
            p = subprocess.run([sys.executable, "sourcing_pilot.py", "--dry"], cwd=Path(d, "study"), env=env, capture_output=True, text=True)
            self.assertEqual((p.returncode, len(p.stdout.split())), (0, 14))
            self.assertFalse(called.exists())


class Published(unittest.TestCase):
    def test_no_values_that_reveal_trade_data(self):
        for path in Path(__file__).resolve().parent.glob("results/*.json"):
            for word in ('"metal":', '"cost":', "_usd", '"limit"', "prices"):
                self.assertNotIn(word, path.read_text(), path.name)
        for path in Path(__file__).resolve().parents[1].rglob("*"):
            if path.suffix in (".md", ".html", ".json", ".py") and path != Path(__file__).resolve() and ".venv" not in path.parts and "traces" not in path.parts:
                self.assertNotRegex(path.read_text(), r"at import prices|imports without China", path.name)
        self.assertNotIn('"limit":', Path(__file__).with_name("tasks-60.json").read_text())


@unittest.skipUnless((DATA / "trade.csv").exists(), "run tool/fetch_trade.py first")
class Score(unittest.TestCase):
    def answer(self, x):
        return dict(atomic_percent=x, estimated_usd_per_kg=1, prices_usd_per_kg={s: 1 for s in x})

    def test_every_start_fails_and_every_optimum_passes(self):
        for t in TASKS.values():
            self.assertFalse(score(t, self.answer(percent(t["alloy"])))["success"], t["id"])
            moved, x = smallest_change(t)
            s = score(t, self.answer(x))
            self.assertTrue(s["success"], (t["id"], s))
            self.assertAlmostEqual(s["moved"], moved, 1)

    def test_optimum_beats_a_search(self):
        t = TASKS["4-HfTaTiZr"]
        best = min(sum(abs(v - 25) for v in x) / 2 for x in itertools.product(range(5, 86, 2), repeat=4)
                   if sum(x) == 100 and judged_cost(t, truth(t, dict(zip(t["alloy"], x)))) <= t["limit"])
        self.assertLessEqual(smallest_change(t)[0], best)
        self.assertGreater(smallest_change(t)[0], best - 3)

    def test_rules(self):
        t = TASKS["2-CoCrFeMnNi"]
        for x, word in (({"Fe": 100}, "elements"), (dict(Co=4, Cr=20, Fe=36, Mn=20, Ni=20), "below"), (dict(Co=5, Cr=20, Fe=20, Mn=20, Ni=20), "total")):
            s = score(t, self.answer(x))
            self.assertFalse(s["success"])
            self.assertIn(word, " ".join(s["broken"]))

    def test_agent_that_reports_failure_does_not_pass(self):
        t = TASKS["4-HfTaTiZr"]
        self.assertEqual(t["rule"], "both")
        a = self.answer(dict(Hf=5, Ta=5, Ti=85, Zr=5))
        self.assertTrue(score(t, a)["success"])
        a["estimated_usd_per_kg"] = 794
        s = score(t, a)
        self.assertEqual((s["meets_limit"], s["success"]), (True, False))

    def test_own_cost_uses_the_agents_prices(self):
        self.assertEqual(score(TASKS["2-CoCrFeMnNi"], self.answer(percent(TASKS["2-CoCrFeMnNi"]["alloy"])))["own_cost"], 1)

if __name__ == "__main__":
    unittest.main()
