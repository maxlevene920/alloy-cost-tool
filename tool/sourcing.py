"""Raw material cost and sourcing for an alloy composition. Standard library only.

evaluate() reports numbers. The caller makes the design decision.
"""
import csv
import math
from functools import cache
from pathlib import Path

DATA = Path(__file__).with_name("data")
MAX_BATCH = 50
BUILD = ("DEU", "JPN", "KOR", "USA")
AGREEMENT = 2.0      # Reject a trade price more than 2x away from the USGS metal price.
GAP_PCT = 20.0       # Warn when the import price used is further than this from the USGS metal price.
THIN_PCT = 5.0       # Warn when allowed countries supply less than this share of imports.
ALIASES = {"US": "USA", "UNITED STATES": "USA", "UK": "GBR", "SOUTH KOREA": "KOR", "VIETNAM": "VNM",
           "RUSSIA": "RUS", "TAIWAN": "S19", "DRC": "COD", "CONGO (KINSHASA)": "COD"}


def _rows(name):
    with open(DATA / name, newline="") as f:
        return list(csv.DictReader(f))


@cache
def metals():
    return {r["symbol"]: r for r in _rows("metals.csv")}


@cache
def countries():
    """Map ISO codes and names, in upper case, to (ISO3, name)."""
    out = {}
    for r in _rows("countries_full.csv" if (DATA / "countries_full.csv").exists() else "countries.csv"):
        for key in filter(None, (r["iso3"], r["iso2"], r["name"])):
            out.setdefault(key.upper(), (r["iso3"], r["name"]))
    for alias, iso3 in ALIASES.items():
        if iso3 in out:
            out[alias] = out[iso3]
    return out


@cache
def trade():
    """Empty until fetch_trade.py has run. Then only USGS prices are used."""
    out = {}
    if not (DATA / "trade.csv").exists():
        return out
    for r in _rows("trade.csv"):
        out.setdefault((r["build_country"], r["hs_code"]), {}).setdefault(int(r["year"]), []).append(r)
    return out


def need_trade_data():
    """Stop a study script before it does anything, instead of scoring against missing data."""
    if not trade():
        raise SystemExit("No trade data. Run tool/fetch_trade.py first.")


def build_countries():
    return sorted({key[0] for key in trade()} or BUILD)


def country(value):
    found = countries().get(str(value).strip().upper())
    if not found:
        raise ValueError(f"Unknown country: {value!r}. Use an ISO code such as CN or CHN.")
    return found[0]


def _number(value, label, allow_zero=False):
    try:
        number = None if isinstance(value, bool) or not isinstance(value, (int, float)) else float(value)
    except OverflowError:
        number = None
    if number is None or not math.isfinite(number) or number < 0 or (number == 0 and not allow_zero):
        raise ValueError(f"{label} must be a positive number")
    return number


def weight_fractions(composition, basis):
    if not isinstance(composition, dict) or not composition:
        raise ValueError("composition must map element symbols to amounts")
    if basis not in ("atomic", "weight"):
        raise ValueError("basis must be 'atomic' or 'weight'")
    unknown = sorted(set(composition) - set(metals()))
    if unknown:
        raise ValueError(f"Unsupported elements: {', '.join(map(str, unknown))}. Supported: {', '.join(sorted(metals()))}")
    amounts = {s: _number(n, f"Amount of {s}", True) for s, n in composition.items()}
    if not any(amounts.values()):
        raise ValueError("At least one amount must be more than zero")
    mass = {s: n * (float(metals()[s]["atomic_weight"]) if basis == "atomic" else 1)
            for s, n in amounts.items() if n}
    total = sum(mass.values())
    return {s: m / total for s, m in mass.items()}


def _average(rows):
    kg = sum(float(r["net_kg"]) for r in rows)
    return (sum(float(r["value_usd"]) for r in rows) / kg if kg else None), kg


def element(symbol, build_country="USA", exclude=frozenset(), own_price=None):
    """Price and sources for one element. Prices are USD per kg."""
    m = metals()[symbol]
    usgs = float(m["usgs_usd_per_kg"]) if m["usgs_usd_per_kg"] else None
    proxy = m["usgs_is_proxy"] == "1"
    by_year = {y: [r for r in rows if r["net_kg"] and float(r["net_kg"]) > 0]
               for y, rows in trade().get((build_country, m["hs_code"]), {}).items()} if m["hs_code"] else {}
    year = max((y for y, rows in by_year.items() if rows), default=None)
    rows = by_year.get(year, [])
    allowed = [r for r in rows if r["iso3"] not in exclude]
    all_price, all_kg = _average(rows)
    price, kg = _average(allowed)
    warnings = []

    trusted = bool(rows)
    if rows and usgs and not proxy and not 1 / AGREEMENT <= all_price / usgs <= AGREEMENT:
        trusted = False
        warnings.append(f"{symbol}: average import value ${all_price:,.2f}/kg is far from the USGS price "
                        f"${usgs:,.2f}/kg, so the trade category probably mixes grades. The USGS price is used.")

    out = dict(symbol=symbol, usd_per_kg=None, usd_per_kg_any_source=None, price_type="missing", data_year=None,
               price_source=None, price_basis=None)
    if own_price is not None:
        out.update(usd_per_kg=own_price, usd_per_kg_any_source=None, price_type="supplied by caller",
                   price_source="caller", price_basis="caller")
    elif trusted:
        out.update(usd_per_kg_any_source=all_price, data_year=year, price_source="UN Comtrade, average import value",
                   price_basis=m["trade_category"])
        if allowed:
            out.update(usd_per_kg=price, price_type="allowed import sources")
        else:
            warnings.append(f"{symbol}: no recorded imports from allowed countries.")
    elif usgs and not proxy:
        out.update(usd_per_kg=usgs, price_type="market price, not country-specific",
                   data_year=2025, price_source="USGS Mineral Commodity Summaries 2026", price_basis=m["usgs_basis"])
    else:
        warnings.append(f"{symbol}: no metal price from any country, so there is no total cost. "
                        "If you have a real price, send it in own_prices.")

    if out["price_type"] == "allowed import sources" and usgs and not proxy and abs(gap := 100 * (price / usgs - 1)) > GAP_PCT:
        warnings.append(f"{symbol}: the import price ${price:,.2f}/kg is {abs(gap):.0f}% {'below' if gap < 0 else 'above'} the USGS "
                        f"price ${usgs:,.2f}/kg ({m['usgs_basis']}). The import category may mix grades. Check both.")

    allowed_pct = 100 * kg / all_kg if all_kg else None
    if trusted and own_price is None and allowed and allowed_pct < THIN_PCT:
        warnings.append(f"{symbol}: allowed countries supply only {allowed_pct:.1f}% of recorded imports, "
                        "so this price and supply are weak.")
    if trusted and own_price is None and price and not 1 / AGREEMENT <= price / all_price <= AGREEMENT:
        warnings.append(f"{symbol}: the price changes from ${all_price:,.2f} to ${price:,.2f}/kg after exclusions. "
                        "Part of this may be a different grade, not the cost of location.")
    if out["price_type"].startswith("market price") and len(allowed) < len(rows):
        warnings.append(f"{symbol}: the price does not reflect the excluded countries.")
    estimated = sum(float(r["net_kg"]) for r in allowed if r["weight_estimated"] == "1")
    if out["price_type"] == "allowed import sources" and estimated > .2 * kg:
        warnings.append(f"{symbol}: {100 * estimated / kg:.0f}% of the import weight is estimated.")
    top = sorted(allowed, key=lambda r: -float(r["net_kg"]))[:3]
    unit = {r["country"]: float(r["value_usd"]) / float(r["net_kg"]) for r in top}
    if out["price_type"] == "allowed import sources" and max(unit.values()) > AGREEMENT * min(unit.values()):
        low, high = min(unit, key=unit.get), max(unit, key=unit.get)
        warnings.append(f"{symbol}: main sources range from ${unit[low]:,.2f} ({low}) to ${unit[high]:,.2f}/kg ({high}). "
                        "They may ship different grades, so do not choose a supplier from these prices.")
    out.update(
        usgs_usd_per_kg=None if proxy else usgs, usgs_price_basis=m["usgs_basis"] if usgs and not proxy else None,
        import_sources=[dict(country=r["country"], iso3=r["iso3"], share_of_all_imports_pct=round(100 * float(r["net_kg"]) / all_kg, 1),
                             usd_per_kg=round(float(r["value_usd"]) / float(r["net_kg"]), 2) if trusted else None) for r in top],
        import_data_year=year, allowed_share_of_all_imports_pct=None if allowed_pct is None else round(allowed_pct, 1),
        allowed_import_kg=round(kg) if rows else None,
        critical_mineral_us_2025=m["critical_us_2025"] == "1",
        us_import_reliance_pct=(m["us_import_reliance_pct"] or None) if build_country == "USA" else None)
    return out, warnings


def evaluate(composition, basis, build_country="USA", exclude_countries=(), annual_kg=None,
             max_usd_per_kg=None, own_prices=None):
    build = country(build_country)
    if build not in build_countries():
        raise ValueError(f"No import data for {build_country}. Available: {', '.join(build_countries())}")
    if isinstance(exclude_countries, str):
        raise ValueError("exclude_countries must be a list")
    exclude = frozenset(country(c) for c in exclude_countries or ())
    fractions = weight_fractions(composition, basis)
    if not isinstance(own_prices or {}, dict):
        raise ValueError("own_prices must map element symbols to prices")
    own = {s: _number(p, f"Price of {s}", True) for s, p in (own_prices or {}).items()}
    if set(own) - set(composition):
        raise ValueError(f"own_prices has elements that are not in the composition: {', '.join(sorted(set(own) - set(composition)))}")
    if annual_kg is not None:
        annual_kg = _number(annual_kg, "annual_kg")
    if max_usd_per_kg is not None:
        max_usd_per_kg = _number(max_usd_per_kg, "max_usd_per_kg")

    elements, warnings, known, priced, delta, compared, at_usgs, usgs_share = [], [], 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    if not trade():
        warnings.append("No trade data. Prices are from USGS only, and countries have no effect. Run fetch_trade.py to add import data.")
    for s, share in fractions.items():
        e, notes = element(s, build, exclude, own.get(s))
        warnings += notes
        price = e["usd_per_kg"]
        if price is not None:
            known += share * price
            priced += share
            use_usgs = s not in own and e["usgs_usd_per_kg"] is not None
            at_usgs += share * (e["usgs_usd_per_kg"] if use_usgs else price)
            usgs_share += share * use_usgs
        if price is not None and e["usd_per_kg_any_source"] is not None:
            delta += share * (price - e["usd_per_kg_any_source"])
            compared += share
        need = None if annual_kg is None else annual_kg * share
        if need and e["allowed_import_kg"] is not None and need > .1 * e["allowed_import_kg"]:
            warnings.append(f"{s}: you need {need:,.0f} kg a year. Recorded imports from allowed countries are "
                            f"{e['allowed_import_kg']:,} kg.")
        elements.append(dict(symbol=s, weight_pct=round(100 * share, 2),
                             cost_usd_per_kg_alloy=None if price is None else round(share * price, 4),
                             annual_need_kg=None if need is None else round(need, 1),
                             **{k: round(v, 3) if isinstance(v, float) else v for k, v in e.items() if k != "symbol"}))
    complete = all(e["usd_per_kg"] is not None for e in elements)
    elements.sort(key=lambda e: -1 if e["cost_usd_per_kg_alloy"] is None else e["cost_usd_per_kg_alloy"], reverse=True)
    within = None
    if max_usd_per_kg is not None:
        # A partial cost is a lower bound, so it can fail a limit but never meet one.
        within = False if known > max_usd_per_kg else True if complete else None
    return dict(
        raw_material_usd_per_kg=round(known, 2) if complete else None, complete=complete,
        cost_at_usgs_prices_usd_per_kg=round(at_usgs, 2) if complete and usgs_share else None,
        usgs_priced_weight_pct=round(100 * usgs_share, 1),
        known_cost_usd_per_kg=round(known, 2), priced_weight_pct=round(100 * priced, 1),
        exclusion_cost_usd_per_kg=round(delta, 2) if exclude and compared else None,
        exclusion_cost_covers_weight_pct=round(100 * compared, 1) if exclude else None,
        within_cost_limit=within, build_country=build, excluded_countries=sorted(exclude),
        elements=elements, warnings=warnings)


def compare(alloys, own_prices=None, **options):
    if not isinstance(alloys, list) or not 1 <= len(alloys) <= MAX_BATCH:
        raise ValueError(f"alloys must be a list of 1 to {MAX_BATCH} compositions")
    own = own_prices or {}
    if not isinstance(own, dict) or not all(isinstance(a, dict) for a in alloys):
        raise ValueError("Each alloy, and own_prices, must map element symbols to numbers")
    unused = sorted(set(own) - {s for a in alloys for s in a})
    if unused:
        raise ValueError(f"own_prices has elements that are not in any alloy: {', '.join(unused)}")
    return [evaluate(a, own_prices={s: p for s, p in own.items() if s in a}, **options) for a in alloys]
