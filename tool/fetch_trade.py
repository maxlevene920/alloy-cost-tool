"""Download annual metal imports by country from the UN Comtrade public preview API.

Writes data/raw/*.json and data/trade.csv. Run: python fetch_trade.py [--refresh]
Saved files are reused, so an interrupted run can continue. Any failed request stops
the run with an error and leaves the old trade.csv in place.
"""
import csv, json, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
RAW = HERE / "data" / "raw"
API = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
PARTNERS = "https://comtradeapi.un.org/files/v1/app/reference/partnerAreas.json"
BUILD = {"USA": 842, "DEU": 276, "JPN": 392, "KOR": 410}
YEARS = (2025, 2024)
CODES = [r["hs_code"] for r in csv.DictReader(open(HERE / "data" / "metals.csv")) if r["hs_code"]]


def download(url):
    for wait in (3, 10, 30, 60, None):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r)
        except Exception as error:
            if wait is None:
                raise SystemExit(f"Failed: {url}\n{error}")
            time.sleep(wait)


def cached(name, url, refresh):
    path = RAW / name
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    data = download(url)
    if "results" not in data and not isinstance(data.get("data"), list):
        raise SystemExit(f"Unexpected reply for {name}: {str(data)[:200]}")
    if data.get("error"):
        raise SystemExit(f"API error for {name}: {data['error']}")
    path.write_text(json.dumps(data))
    time.sleep(1.5)
    return data


def main(refresh=False):
    RAW.mkdir(parents=True, exist_ok=True)
    areas = {a["id"]: a for a in cached("partners.json", PARTNERS, refresh)["results"]}
    known = [[a["PartnerCodeIsoAlpha3"], a.get("PartnerCodeIsoAlpha2", ""), a["text"]] for a in areas.values()
             if a["id"] and a.get("PartnerCodeIsoAlpha3") and not a.get("isGroup") and not a.get("entryExpiredDate")]
    with open(HERE / "data" / "countries_full.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["iso3", "iso2", "name"])
        w.writerows(known)
    rows = []
    for iso, code in BUILD.items():
        for year in YEARS:
            for hs in CODES:
                url = (f"{API}?reporterCode={code}&period={year}&cmdCode={hs}&flowCode=M"
                       "&customsCode=C00&motCode=0&partner2Code=0")
                data = cached(f"{iso}-{year}-{hs}.json", url, refresh)["data"]
                if len(data) >= 500:
                    raise SystemExit(f"{iso} {year} {hs} hit the 500 row limit")
                for r in data:
                    if r["partnerCode"] == 0 or not r.get("primaryValue"):
                        continue
                    a = areas.get(r["partnerCode"], {})
                    rows.append([iso, year, hs, a.get("PartnerCodeIsoAlpha3", ""), a.get("PartnerCodeIsoAlpha2", ""),
                                 a.get("text", r["partnerCode"]), r.get("netWgt") or "", round(r["primaryValue"], 2),
                                 int(bool(r.get("isNetWgtEstimated")))])
        print(iso, "done", flush=True)
    tmp = HERE / "data" / "trade.tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow("build_country year hs_code iso3 iso2 country net_kg value_usd weight_estimated".split())
        w.writerows(rows)
    tmp.replace(HERE / "data" / "trade.csv")
    print(len(rows), "rows")


if __name__ == "__main__":
    main("--refresh" in sys.argv)
