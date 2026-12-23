"""Run: python -m unittest -v  (needs requirements.txt and httpx for the HTTP test)"""
import asyncio
import json
import unittest
from unittest.mock import patch

import sourcing
from sourcing import compare, evaluate


def row(iso3, kg, usd, est="0"):
    return dict(iso3=iso3, iso2="", country=iso3, net_kg=str(kg), value_usd=str(usd), weight_estimated=est)


# Titanium: China 100 kg at $10, Japan 300 kg at $14. All sources average $13.
# Aluminum: only China. Rhenium: far from the USGS metal price.
FAKE = {("USA", "810820"): {2025: [row("CHN", 100, 1000), row("JPN", 300, 4200)]},
        ("USA", "760110"): {2025: [row("CHN", 100, 400)]},
        ("USA", "811241"): {2025: [row("CHN", 100, 1000)]},
        ("USA", "750210"): {2025: [], 2024: [row("CAN", 1000, 15000, "1")]}}


class Core(unittest.TestCase):
    def setUp(self):
        p = patch.object(sourcing, "trade", lambda: FAKE)
        p.start()
        self.addCleanup(p.stop)

    def get(self, comp, **kw):
        return evaluate(comp, kw.pop("basis", "weight"), **kw)

    def test_average_and_exclusion(self):
        self.assertEqual(self.get({"Ti": 1})["raw_material_usd_per_kg"], 13)
        r = self.get({"Ti": 1}, exclude_countries=["CN"])
        self.assertEqual((r["raw_material_usd_per_kg"], r["exclusion_cost_usd_per_kg"]), (14, 1))
        self.assertEqual(r["elements"][0]["allowed_share_of_all_imports_pct"], 75)
        self.assertEqual([s["iso3"] for s in r["elements"][0]["import_sources"]], ["JPN"])

    def test_atomic_to_weight(self):
        r = self.get({"Ti": 1, "Ni": 1}, basis="atomic")
        ti = 47.867 / (47.867 + 58.693)
        self.assertEqual(r["raw_material_usd_per_kg"], round(13 * ti + 15 * (1 - ti), 2))

    def test_scale_does_not_matter(self):
        self.assertEqual(self.get({"Ti": 1, "Ni": 3}), self.get({"Ti": 25, "Ni": 75}))

    def test_missing_is_never_zero_or_a_pass(self):
        r = self.get({"Ti": 50, "Nb": 50}, max_usd_per_kg=100)
        self.assertIsNone(r["raw_material_usd_per_kg"])
        self.assertIsNone(r["within_cost_limit"])
        self.assertEqual((r["complete"], r["known_cost_usd_per_kg"], r["priced_weight_pct"]), (False, 6.5, 50))
        self.assertIs(self.get({"Ti": 50, "Nb": 50}, max_usd_per_kg=6)["within_cost_limit"], False)

    def test_no_allowed_source_is_missing(self):
        r = self.get({"Al": 1}, exclude_countries=["China"])
        self.assertFalse(r["complete"])
        self.assertIsNone(r["exclusion_cost_usd_per_kg"])

    def test_limit_boundary(self):
        for limit, ok in ((12.99, False), (13, True), (13.01, True)):
            self.assertIs(self.get({"Ti": 1}, max_usd_per_kg=limit)["within_cost_limit"], ok)

    def test_unreliable_trade_price_uses_usgs(self):
        e = self.get({"Re": 1}, exclude_countries=["CN"])["elements"][0]
        self.assertEqual((e["usd_per_kg"], e["price_type"]), (2600, "market price, not country-specific"))

        self.assertTrue(any("does not reflect" in w for w in self.get({"Re": 1}, exclude_countries=["CN"])["warnings"]))

    def test_large_price_change_warns(self):
        fake = {("USA", "810820"): {2025: [row("CHN", 900, 9000), row("JPN", 100, 5000)]}}
        with patch.object(sourcing, "trade", lambda: fake):
            r = self.get({"Ti": 1}, exclude_countries=["CN"])
        self.assertEqual(r["raw_material_usd_per_kg"], 50)
        self.assertIn("different grade,", " ".join(r["warnings"]))

    def test_usgs_price_is_shown_and_large_gaps_warn(self):
        usgs = float(sourcing.metals()["Ti"]["usgs_usd_per_kg"])
        r = self.get({"Ti": 1})     # $13 against $12: 8%
        self.assertEqual((r["cost_at_usgs_prices_usd_per_kg"], r["elements"][0]["usgs_usd_per_kg"], r["warnings"]), (usgs, usgs, []))
        fake = {("USA", "810820"): {2025: [row("JPN", 100, 900)]}}
        with patch.object(sourcing, "trade", lambda: fake):
            r = self.get({"Ti": 1})
        self.assertIn("25% below the USGS", r["warnings"][0])

    def test_usgs_total_never_uses_a_proxy_or_hides_a_gap(self):
        self.assertIsNone(self.get({"Ti": 1, "Nb": 1})["cost_at_usgs_prices_usd_per_kg"])
        r = self.get({"Ti": 1, "Nb": 1}, own_prices={"Nb": 60})
        self.assertEqual((r["cost_at_usgs_prices_usd_per_kg"], r["usgs_priced_weight_pct"]), (36, 50))
        self.assertIsNone([e for e in r["elements"] if e["symbol"] == "Nb"][0]["usgs_usd_per_kg"])

    def test_no_proxy_prices(self):
        r = self.get({"Nb": 1})
        self.assertEqual((r["complete"], r["elements"][0]["price_type"]), (False, "missing"))
        self.assertIn("from any country", r["warnings"][0])
        with self.assertRaises(TypeError):
            self.get({"Nb": 1}, allow_proxies=True)

    def test_zero_amount_is_left_out(self):
        self.assertEqual(self.get({"Ti": 1, "Ni": 0}), self.get({"Ti": 1}))

    def test_source_price_spread_warns(self):
        fake = {("USA", "810820"): {2025: [row("JPN", 100, 1000), row("CAN", 100, 2100)]}}
        with patch.object(sourcing, "trade", lambda: fake):
            self.assertIn("different grades", " ".join(self.get({"Ti": 1})["warnings"]))

    def test_compare_own_prices(self):
        r = compare([{"Nb": 1}, {"Ti": 1}], basis="weight", own_prices={"Nb": 60})
        self.assertEqual([x["raw_material_usd_per_kg"] for x in r], [60, 13])
        with self.assertRaises(ValueError):
            compare([{"Ti": 1}], basis="weight", own_prices={"Nb": 60})

    def test_own_price_wins(self):
        r = self.get({"Nb": 1, "Ti": 1}, own_prices={"Nb": 60, "Ti": 20}, exclude_countries=["CN"])
        self.assertEqual(r["raw_material_usd_per_kg"], 40)
        self.assertIsNone(r["exclusion_cost_usd_per_kg"])

    def test_older_year_and_estimated_weight(self):
        r = self.get({"Ni": 1})
        self.assertEqual(r["elements"][0]["data_year"], 2024)
        self.assertIn("estimated", r["warnings"][0])

    def test_annual_need(self):
        self.assertFalse(self.get({"Ti": 1}, annual_kg=40)["warnings"])
        r = self.get({"Ti": 1}, annual_kg=41)
        self.assertEqual(r["elements"][0]["annual_need_kg"], 41)
        self.assertIn("you need 41 kg", r["warnings"][0])

    def test_bad_input(self):
        for comp, kw in (({}, {}), ({"Xx": 1}, {}), ({"Ti": 0}, {}), ({"Ti": -1}, {}), ({"Ti": float("nan")}, {}),
                         ({"Ti": True}, {}), ({"Ti": "1"}, {}), ({"Ti": 1}, dict(basis="percent")),
                         ({"Ti": 1}, dict(exclude_countries=["Narnia"])), ({"Ti": 1}, dict(exclude_countries="CN")),
                         ({"Ti": 1}, dict(build_country="BRA")), ({"Ti": 1}, dict(own_prices={"Ni": 5})),
                         ({"Ti": 1}, dict(annual_kg=0))):
            with self.subTest(comp=comp, kw=kw), self.assertRaises(ValueError):
                self.get(comp, **dict(kw))

    def test_compare_limits_and_order(self):
        r = compare([{"Ni": 1}, {"Ti": 1}], basis="weight")
        self.assertEqual([x["raw_material_usd_per_kg"] for x in r], [15, 13])
        for bad in ([], [{"Ti": 1}] * 51, {"Ti": 1}):
            with self.assertRaises(ValueError):
                compare(bad, basis="weight")


class NoTradeData(unittest.TestCase):
    def test_usgs_prices_work_and_warn(self):
        with patch.object(sourcing, "trade", dict):
            r = evaluate({"Co": 1, "Cr": 1, "Ni": 1}, "atomic", exclude_countries=["CN"])
            self.assertEqual(r["raw_material_usd_per_kg"], 25.26)
            self.assertIn("No trade data", r["warnings"][0])
            self.assertFalse(evaluate({"Fe": 1}, "atomic")["complete"])


@unittest.skipUnless((sourcing.DATA / "trade.csv").exists(), "run fetch_trade.py first")
class RealData(unittest.TestCase):
    def test_files_are_consistent(self):
        self.assertEqual(sourcing.build_countries(), ["DEU", "JPN", "KOR", "USA"])
        for symbol, m in sourcing.metals().items():
            if m["hs_code"]:
                self.assertIn(("USA", m["hs_code"]), sourcing.trade(), symbol)
        for name in ("US", "China", "CN", "chn", "UK", "Japan", "Taiwan", "South Korea", "Russia", "DRC"):
            sourcing.country(name)

    def test_every_element_and_country_runs(self):
        for c in sourcing.build_countries():
            for s in sourcing.metals():
                json.dumps(evaluate({s: 1}, "atomic", c, ["CN"]), allow_nan=False)


class Interfaces(unittest.TestCase):
    ARGS = dict(composition={"Al": 1, "Cr": 1, "Fe": 1, "Ni": 1, "Ti": 1}, basis="atomic", exclude_countries=["CN"])

    def test_mcp_stdio_matches_library(self):
        import sys
        from pathlib import Path
        from mcp import Client, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def go():
            here = Path(__file__).parent
            params = StdioServerParameters(command=sys.executable, args=[str(here / "server.py")])
            async with Client(stdio_client(params)) as client:
                names = {t.name for t in (await client.list_tools()).tools}
                good = await client.call_tool("evaluate_alloy", self.ARGS)
                many = await client.call_tool("compare_alloys", dict(alloys=[{"Ti": 1}], basis="weight"))
                bad = await client.call_tool("evaluate_alloy", dict(composition={"Xx": 1}, basis="atomic"))
                return names, good, many, bad
        names, good, many, bad = asyncio.run(go())
        self.assertEqual(names, {"evaluate_alloy", "compare_alloys"})
        self.assertEqual(good.structured_content, evaluate(**self.ARGS))
        self.assertEqual(many.structured_content["results"], compare([{"Ti": 1}], basis="weight"))
        self.assertTrue(bad.is_error)
        self.assertIn("Unsupported elements: Xx", bad.content[0].text)

    def test_http_matches_library(self):
        from starlette.testclient import TestClient
        from api import app
        c = TestClient(app)
        self.assertEqual(c.post("/v1/evaluate", json=self.ARGS).json(), evaluate(**self.ARGS))
        self.assertEqual(len(c.post("/v1/compare", json=dict(alloys=[{"Ti": 1}] * 2, basis="atomic")).json()["results"]), 2)
        for body in (b"no", b"[]", b"{}", b'{"composition":{"Ti":1},"basis":"atomic","nope":1}',
                     b'{"composition":{"Ti":1},"basis":"atomic","own_prices":[1]}',
                     b'{"composition":{"Ti":1' + b"0" * 400 + b'},"basis":"atomic"}'):
            self.assertEqual(c.post("/v1/evaluate", content=body).status_code, 400)
        for body in (dict(alloys=[1], basis="atomic"), dict(alloys=[{"Ti": 1}], basis="atomic", own_prices=[1])):
            self.assertEqual(c.post("/v1/compare", json=body).status_code, 400)


class Trace(unittest.TestCase):
    def test_logs_input_output_and_errors_only_when_on(self):
        import os
        import tempfile
        import trace_log
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.jsonl")
            args = dict(composition={"Ti": 1}, basis="atomic")
            with patch.dict(os.environ, {"ALLOY_TRACE": path, "ALLOY_TRACE_RUN": "r1"}):
                good = trace_log.call("mcp", "evaluate_alloy", evaluate, args)
                with self.assertRaises(ValueError):
                    trace_log.call("mcp", "evaluate_alloy", evaluate, dict(composition={"Xx": 1}, basis="atomic"))
            with patch.dict(os.environ):
                os.environ.pop("ALLOY_TRACE", None)
                trace_log.call("mcp", "evaluate_alloy", evaluate, args)
            with open(path) as f:
                a, b = map(json.loads, f)
        self.assertEqual((a["run"], a["input"], a["output"]), ("r1", args, good))
        self.assertIn("Unsupported elements", b["error"])


if __name__ == "__main__":
    unittest.main()
