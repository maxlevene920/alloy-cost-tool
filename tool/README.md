# Alloy sourcing tool

Send an alloy composition. Get raw material cost, import sources, and the cost of avoiding a country. Use the numbers in your own design tradeoff.

## Start

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest
```

**HTTP API:** `.venv/bin/python api.py`, then:

```
curl -X POST http://127.0.0.1:8765/v1/evaluate -d '{
  "composition": {"Co": 1, "Cr": 1, "Ni": 1},
  "basis": "atomic", "build_country": "US", "exclude_countries": ["CN"]}'
```

`/v1/compare` takes `alloys`, a list of up to 50 compositions, with the same settings.

**MCP:** run `.venv/bin/python server.py` from an MCP client. For Claude Code, use full paths:

```
claude mcp add alloy-sourcing -- /full/path/.venv/bin/python /full/path/server.py
```

## Input

| Field | Meaning |
|---|---|
| `composition` | Element symbols and amounts. Required. |
| `basis` | `atomic` or `weight`. Required. |
| `build_country` | USA (default), DEU, JPN, or KOR |
| `exclude_countries` | Names or ISO codes. Hong Kong is separate from China. |
| `annual_kg` | Alloy you need each year. Adds a warning when supply is small. |
| `max_usd_per_kg` | Optional cost limit |
| `own_prices` | Your own USD per kg by element |

## Main output

| Field | Meaning |
|---|---|
| `raw_material_usd_per_kg` | Total cost. Null when any price is missing. |
| `cost_at_usgs_prices_usd_per_kg` | Second estimate: USGS metal prices where they exist, import prices for the rest. It does not depend on location. |
| `known_cost_usd_per_kg` | Cost of the elements that have a price. A lower bound when incomplete. |
| `exclusion_cost_usd_per_kg` | Allowed sources compared with the current import mix |
| `within_cost_limit` | True, false, or null when unknown |
| `elements` | Price, price type, year, sources, and cost share for each element |
| `warnings` | Weak, old, or missing data |

## Trace log

Set `ALLOY_TRACE=/path/calls.jsonl` to log every call: time, input, output or error, and duration. Add `ALLOY_TRACE_RUN` to label a run. It is off by default, because the log holds your alloys and private prices.

## How prices work

1. Your own price, if you give one.
2. The average import value per kg from allowed countries, from UN Comtrade.
3. The USGS metal price, when the import value differs from it by more than 2 times or no import category exists.
4. Otherwise, missing.

The tool shows the USGS metal price beside the import price, and warns when they differ by more than 20%.

## Limits

- Import values are yearly averages, not quotes. Grades and forms can differ between countries, so a small or negative exclusion cost may not be real.
- Import source is not the full supply chain. Metal from Japan may start as ore from another country.
- Domestic production is not included.
- Processing, scrap, labor, tariffs, and lab-grade premiums are not included.
- Niobium and vanadium have no clean import category, so they have no price. The tool never uses ore, oxide, scrap, or ferroalloy prices in their place.

## Data

- `data/trade.csv`: [UN Comtrade](https://comtradeplus.un.org/), 2024 and 2025. Download with `python fetch_trade.py`. It takes about 20 minutes. It is not in this repository, because the UN reuse terms are not confirmed. Without it, the tool uses USGS prices only and cannot show source countries. These elements then have no price: C, Ca, Fe, Li, Mn, Mo, Nb, Ta, V, and W. An alloy with one of them has no total cost, unless you send your own price.
- `data/countries.csv`: a short list of supplier countries. The download adds the full list in `data/countries_full.csv`.
- `data/metals.csv`: import category, USGS 2025 price, US critical mineral status, and US import reliance. Source: [USGS](https://doi.org/10.5066/P1WKQ63T).
