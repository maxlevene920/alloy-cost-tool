# Alloy cost tool for AI scientists

Some labs use AI to design new metal alloys. This tool gives the AI the raw metal cost and the source countries while it designs. It runs as an MCP server or an HTTP API.

I also tested if the AI needs it. My first test looked great, but it was unfair. The short story is in [docs/index.html](docs/index.html).

## Try it

Needs Python 3.11 or later.

```
cd tool
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest
.venv/bin/python -c "import sourcing; r = sourcing.evaluate({'Co': 1, 'Cr': 1, 'Ni': 1}, 'atomic'); print(r['raw_material_usd_per_kg'])"
```

This prints 25.26, the cost in USD per kg at US Geological Survey prices.

For import prices and source countries, run `.venv/bin/python fetch_trade.py`. It downloads UN Comtrade data and takes about 20 minutes. All settings are in [tool/README.md](tool/README.md).

## What I tested

One AI model, Claude Sonnet 5.5, on December 22 and 23, 2026.

| Test | Result | Weakness |
|---|---|---|
| Design 60 alloys under a cost limit | With the tool: 58. With web search available: 3 (14 of the 60 did not use it). With no data: 3. | I set the limits and graded the answers with the tool's own prices |
| Compare prices with outside sources, 19 alloys | A tie: the AI's memory was closer for 10, the tool for 9 | Few alloys. The iron price came from the tool. You cannot check this one here, because the outside prices are private. |
| Estimate China's share of metal imports, 88 answers | The AI was 10 percentage points off on average, and 8 in a second group that could search the web (10 answers, no searches made). My rule was to stop at 10 or less, so I stopped. | Graded with the tool's own trade data |
| Pick a cheaper alloy of similar strength, 10 alloys | The AI was right for 7. Always picking the cheapest got 5. | Few alloys, costs graded with the tool's own prices, and published strengths vary a lot |

**What I learned:** first test what the AI already knows, and never grade a tool with its own data.

Scripts and results are in [study](study/README.md).

## Data and limits

- Prices are raw metal only. They do not include processing, scrap, labor or tariffs.
- The tool does not predict strength.
- US prices: [USGS Mineral Commodity Summaries 2026](https://doi.org/10.5066/P1WKQ63T).
- Alloy strengths: [MPEA dataset](https://github.com/CitrineInformatics/MPEA_dataset), Apache License 2.0. A copy is in `data/mpea`.
- Not included: the UN trade data, and the outside prices from the 19-alloy check. I do not have confirmed permission to share them.

I directed the project and made the decisions. An AI coding assistant wrote the code and ran the tests.

## License

The code uses the [MIT License](LICENSE). The files in `data/mpea` use the Apache License 2.0.
