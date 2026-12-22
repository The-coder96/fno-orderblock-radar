"""
Build verified live NSE F&O equity universe (from official NSE fo_mktlots.csv)
with a single clean primary sector per stock for Sector X-Ray & sector-cap rules.
"""

import csv
import io
import json
import os
import urllib.request

PROTO_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(PROTO_DIR, ".."))
MANIFEST_PATH = os.path.join(REPO_ROOT, "backtest", "cache", "stocks", "stock_manifest.json")
CONFIG_DIR = os.path.join(PROTO_DIR, "config")
os.makedirs(CONFIG_DIR, exist_ok=True)

# Priority order: assign each stock its most specific sector (avoiding overlapping broad buckets)
SECTOR_PRIORITY = [
    ("Nifty PSU Bank", "PSU BANK"),
    ("Nifty Bank", "BANK"),
    ("Nifty Pharma", "PHARMA"),
    ("Nifty IT", "IT"),
    ("Nifty Auto", "AUTO"),
    ("Nifty Realty", "REALTY"),
    ("Nifty Metal", "METAL"),
    ("Nifty FMCG", "FMCG"),
    ("Nifty Energy", "ENERGY"),
    ("Nifty Fin Service", "FIN SERVICE"),
    ("Nifty Infra", "INFRA"),
    ("Nifty PSE", "PSE"),
    ("Nifty Consumption", "CONSUMER"),
    ("Nifty MNC", "MNC"),
]

# Explicit clean mapping for F&O stocks outside stock_manifest.json (36 symbols)
EXTRA_SECTOR_MAP = {
    "ACUTAAS": "PHARMA",
    "ALKEM": "PHARMA",
    "AMBER": "CONSUMER",
    "ANANDRATHI": "FIN SERVICE",
    "ANGELONE": "FIN SERVICE",
    "ATHERENERG": "AUTO",
    "BANDHANBNK": "BANK",
    "CAMS": "FIN SERVICE",
    "CDSL": "FIN SERVICE",
    "COROMANDEL": "CHEMICALS",
    "CROMPTON": "CONSUMER",
    "CUB": "BANK",
    "DATAPATTNS": "DEFENCE",
    "DELHIVERY": "LOGISTICS",
    "FORCEMOT": "AUTO",
    "ICICILIFE": "FIN SERVICE",
    "INOXWIND": "ENERGY",
    "KARURVYSYA": "BANK",
    "KAYNES": "CAP GOODS",
    "KFINTECH": "FIN SERVICE",
    "KPITTECH": "IT",
    "MANAPPURAM": "FIN SERVICE",
    "NAM-INDIA": "FIN SERVICE",
    "NAVINFLUOR": "CHEMICALS",
    "NBCC": "INFRA",
    "PETRONET": "ENERGY",
    "PGEL": "CONSUMER",
    "PNBHOUSING": "FIN SERVICE",
    "RBLBANK": "BANK",
    "SAGILITY": "IT",
    "SHREECEM": "CEMENT",
    "SONACOMS": "AUTO",
    "SYRMA": "CAP GOODS",
    "TATAELXSI": "IT",
    "UJJIVANSFB": "BANK",
    "UNOMINDA": "AUTO",
}

# Refine generic manifest buckets for clarity in Market X-Ray
SYMBOL_OVERRIDE = {
    "BEL": "DEFENCE",
    "HAL": "DEFENCE",
    "BDL": "DEFENCE",
    "MAZDOCK": "DEFENCE",
    "BHEL": "CAP GOODS",
    "SIEMENS": "CAP GOODS",
    "ABB": "CAP GOODS",
    "CGPOWER": "CAP GOODS",
    "CUMMINSIND": "CAP GOODS",
    "LT": "INFRA",
    "ULTRACEMCO": "CEMENT",
    "AMBUJACEM": "CEMENT",
    "GRASIM": "CEMENT",
    "DALBHARAT": "CEMENT",
    "SRF": "CHEMICALS",
    "PIIND": "CHEMICALS",
    "PIDILITIND": "CHEMICALS",
    "TATACHEM": "CHEMICALS",
    "UPL": "CHEMICALS",
    "SOLARINDS": "CHEMICALS",
    "HDFCAMC": "FIN SERVICE",
    "360ONE": "FIN SERVICE",
    "LICHSGFIN": "FIN SERVICE",
    "MUTHOOTFIN": "FIN SERVICE",
    "MCX": "FIN SERVICE",
    "BSE": "FIN SERVICE",
    "BLUESTARCO": "CONSUMER",
    "VOLTAS": "CONSUMER",
    "HAVELLS": "CONSUMER",
    "VMM": "CONSUMER",
    "DMART": "CONSUMER",
    "NYKAA": "CONSUMER",
    "DIXON": "CONSUMER",
    "TITAN": "CONSUMER",
    "TRENT": "CONSUMER",
    "NAUKRI": "NEW-AGE",
    "ETERNAL": "NEW-AGE",
    "PAYTM": "NEW-AGE",
    "POLICYBZR": "NEW-AGE",
    "SWIGGY": "NEW-AGE",
    "BHARTIARTL": "TELECOM",
    "IDEA": "TELECOM",
    "INDUSTOWER": "TELECOM",
    "WAAREEENER": "ENERGY",
    "PREMIERENE": "ENERGY",
    "ADANIGREEN": "ENERGY",
    "ADANIENSOL": "ENERGY",
    "SUZLON": "ENERGY",
    "ADANIENT": "INFRA",
    "GMRAIRPORT": "INFRA",
    "APOLLOHOSP": "PHARMA",
    "MAXHEALTH": "PHARMA",
    "FORTIS": "PHARMA",
    "JINDALSTEL": "METAL",
    "HINDZINC": "METAL",
    "NATIONALUM": "METAL",
    "APLAPOLLO": "METAL",
    "KALYANKJIL": "CONSUMER",
    "JUBLFOOD": "CONSUMER",
    "COFORGE": "IT",
    "PERSISTENT": "IT",
    "MPHASIS": "IT",
    "OFSS": "IT",
    "PHOENIXLTD": "REALTY",
    "OBEROIRLTY": "REALTY",
    "PRESTIGE": "REALTY",
    "LODHA": "REALTY",
    "GODREJPROP": "REALTY",
    "DLF": "REALTY",
    "TIINDIA": "AUTO",
    "MOTHERSON": "AUTO",
    "EXIDEIND": "AUTO",
    "BHARATFORG": "AUTO",
    "BOSCHLTD": "AUTO",
    "ASHOKLEY": "AUTO",
    "UNITDSPR": "FMCG",
    "RADICO": "FMCG",
    "PATANJALI": "FMCG",
    "MARICO": "FMCG",
    "GODREJCP": "FMCG",
    "COLPAL": "FMCG",
    "DABUR": "FMCG",
    "BRITANNIA": "FMCG",
    "NESTLEIND": "FMCG",
    "TATACONSUM": "FMCG",
    "HINDUNILVR": "FMCG",
    "ITC": "FMCG",
    "VBL": "FMCG",
    "ASIANPAINT": "CONSUMER",
    "PIDILITIND": "CHEMICALS",
    "POLYCAB": "CAP GOODS",
    "KEI": "CAP GOODS",
    "SUPREMEIND": "CAP GOODS",
    "ASTRAL": "CAP GOODS",
    "CONCOR": "LOGISTICS",
    "INDIGO": "AVIATION",
    "INDHOTEL": "CONSUMER",
    "IRCTC": "CONSUMER",
    "IRFC": "FIN SERVICE",
    "PFC": "FIN SERVICE",
    "RECLTD": "FIN SERVICE",
    "CHOLAFIN": "FIN SERVICE",
    "SHRIRAMFIN": "FIN SERVICE",
    "BAJFINANCE": "FIN SERVICE",
    "BAJAJFINSV": "FIN SERVICE",
    "JIOFIN": "FIN SERVICE",
    "SBICARD": "FIN SERVICE",
    "SBILIFE": "FIN SERVICE",
    "HDFCLIFE": "FIN SERVICE",
    "ICICIGI": "FIN SERVICE",
    "MFSL": "FIN SERVICE",
    "LTF": "FIN SERVICE",
    "M&MFIN": "FIN SERVICE",
    "ABCAPITAL": "FIN SERVICE",
    "MANAPPURAM": "FIN SERVICE",
    "HUDCO": "FIN SERVICE",
    "IREDA": "FIN SERVICE",
}


def pick_primary_sector(sym: str, raw_sectors: list[str]) -> str:
    if sym in SYMBOL_OVERRIDE:
        return SYMBOL_OVERRIDE[sym]
    if sym in EXTRA_SECTOR_MAP:
        return EXTRA_SECTOR_MAP[sym]
    s_set = set(raw_sectors)
    for manifest_name, short_label in SECTOR_PRIORITY:
        if manifest_name in s_set:
            return short_label
    return "OTHER"


def main():
    req = urllib.request.Request(
        "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    body = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
    lines = body.splitlines()
    idx = next(i for i, l in enumerate(lines) if "Derivatives on Individual Securities" in l)
    syms = []
    for row in csv.reader(lines[idx + 1 :]):
        if len(row) >= 2:
            s = row[1].strip()
            if s and s.upper() != "SYMBOL":
                syms.append(s)
    syms = sorted(set(syms))

    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    s2sec = manifest.get("stock_to_sectors", {})

    entries = []
    sector_counts = {}
    for s in syms:
        sec = pick_primary_sector(s, s2sec.get(s, []))
        entries.append({"symbol": s, "sector": sec, "yahoo": f"{s}.NS", "fyers": f"NSE:{s}-EQ"})
        sector_counts[sec] = sector_counts.get(sec, 0) + 1

    out_path = os.path.join(CONFIG_DIR, "fno_universe.json")
    payload = {
        "source": "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv",
        "count": len(entries),
        "sector_counts": dict(sorted(sector_counts.items(), key=lambda x: -x[1])),
        "stocks": entries,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    print(f"Saved {len(entries)} NSE F&O stocks to {out_path}")
    print("Sector counts:", payload["sector_counts"])


if __name__ == "__main__":
    main()
