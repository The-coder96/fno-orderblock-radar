"""
NSE F&O UDiFF BhavCopy EOD Open Interest Loader (Zero Fyers Calls).
Downloads the latest official NSE F&O BhavCopy ZIP once per day, caches locally,
and extracts for every individual F&O stock:
  - Aggregated active-series Stock Futures OI buildup:
      * LONG BUILDUP   (Price Chg > 0, OI Chg > 0)
      * SHORT BUILDUP  (Price Chg < 0, OI Chg > 0)
      * SHORT COVERING (Price Chg > 0, OI Chg < 0)
      * LONG UNWINDING (Price Chg < 0, OI Chg < 0)
  - OI change %, futures price change %, total OI
  - Nearest monthly expiry Max Call OI strike wall (CE Wall), Max Put OI strike wall (PE Wall), and PCR
Note: Strictly EOD previous-session positioning (used as a separate confirmation badge,
never mixed into live intraday Strength ranking!).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import urllib.request
import zipfile
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
CACHE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "cache"))
os.makedirs(CACHE_DIR, exist_ok=True)


def _download_bhavcopy_bytes(target_date: dt.date) -> tuple[bytes | None, str]:
    ymd = target_date.strftime("%Y%m%d")
    url = f"https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.nseindia.com/",
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status == 200:
                return resp.read(), str(target_date)
    except Exception:
        pass
    return None, ""


def fetch_eod_bhavcopy_oi(symbols: list[str], force_refresh: bool = False) -> dict:
    """
    Returns dict:
      {
        "bhav_date": "2026-12-18",
        "source": "NSE F&O UDiFF BhavCopy (EOD)",
        "stocks": {
          "RELIANCE": {
            "buildup": "LONG BUILDUP",
            "short_tag": "LB",
            "oi_chg_pct": 8.42,
            "fut_chg_pct": 1.65,
            "total_oi": 123456000,
            "ce_wall": 1500.0,
            "pe_wall": 1400.0,
            "pcr": 0.86,
            "expiry": "2026-12-31"
          }, ...
        }
      }
    """
    today_ist = dt.datetime.now(IST).date()
    cache_path = os.path.join(CACHE_DIR, f"bhavcopy_oi_{today_ist.strftime('%Y-%m-%d')}.json")
    if not force_refresh and os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if cached.get("stocks"):
                return cached
        except Exception:
            pass

    # Look back up to 10 calendar days for the most recent available NSE F&O BhavCopy
    zip_bytes, bhav_date = None, ""
    for back in range(0, 11):
        cand = today_ist - dt.timedelta(days=back)
        if cand.weekday() >= 5:
            continue
        b, d_str = _download_bhavcopy_bytes(cand)
        if b:
            zip_bytes, bhav_date = b, d_str
            break

    if not zip_bytes:
        return {"bhav_date": "", "source": "Unavailable", "stocks": {}}

    sym_set = set(symbols)
    fut_agg: dict[str, dict] = {}
    opt_strikes: dict[str, dict] = {}  # sym -> {expiry -> {"CE": {strike: oi}, "PE": {strike: oi}}}

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        csv_name = zf.namelist()[0]
        with zf.open(csv_name) as cf:
            reader = csv.DictReader(io.TextIOWrapper(cf, encoding="utf-8", errors="ignore"))
            for row in reader:
                sym = (row.get("TckrSymb") or "").strip()
                if sym not in sym_set:
                    continue
                inst = (row.get("FinInstrmTp") or "").strip().upper()
                exp = (row.get("XpryDt") or "").strip()
                try:
                    oi = float(row.get("OpnIntrst") or 0.0)
                    chg_oi = float(row.get("ChngInOpnIntrst") or 0.0)
                    cls_p = float(row.get("ClsPric") or 0.0)
                    prv_p = float(row.get("PrvsClsgPric") or 0.0)
                except ValueError:
                    continue

                if inst == "STF":  # Stock Futures
                    slot = fut_agg.setdefault(
                        sym,
                        {
                            "total_oi": 0.0,
                            "chg_oi": 0.0,
                            "near_exp": exp,
                            "near_cls": cls_p,
                            "near_prv": prv_p,
                        },
                    )
                    slot["total_oi"] += oi
                    slot["chg_oi"] += chg_oi
                    if exp and exp < slot["near_exp"]:
                        slot["near_exp"] = exp
                        slot["near_cls"] = cls_p
                        slot["near_prv"] = prv_p
                elif inst == "STO":  # Stock Options
                    opt_tp = (row.get("OptnTp") or "").strip().upper()
                    if opt_tp not in ("CE", "PE"):
                        continue
                    try:
                        strike = float(row.get("StrkPric") or 0.0)
                    except ValueError:
                        continue
                    if strike <= 0:
                        continue
                    s_map = opt_strikes.setdefault(sym, {}).setdefault(exp, {"CE": {}, "PE": {}})
                    s_map[opt_tp][strike] = s_map[opt_tp].get(strike, 0.0) + oi

    stocks_out: dict[str, dict] = {}
    for sym in symbols:
        fa = fut_agg.get(sym)
        if not fa:
            continue
        tot_oi = fa["total_oi"]
        chg_oi = fa["chg_oi"]
        prev_oi = tot_oi - chg_oi
        oi_chg_pct = (chg_oi / prev_oi * 100.0) if prev_oi > 0 else 0.0
        fut_chg_pct = ((fa["near_cls"] - fa["near_prv"]) / fa["near_prv"] * 100.0) if fa["near_prv"] > 0 else 0.0

        if fut_chg_pct >= 0 and oi_chg_pct >= 0:
            buildup, tag = "LONG BUILDUP", "LB"
        elif fut_chg_pct < 0 and oi_chg_pct >= 0:
            buildup, tag = "SHORT BUILDUP", "SB"
        elif fut_chg_pct >= 0 and oi_chg_pct < 0:
            buildup, tag = "SHORT COVERING", "SC"
        else:
            buildup, tag = "LONG UNWINDING", "LU"

        ce_wall, pe_wall, pcr, near_exp = None, None, None, fa["near_exp"]
        om = opt_strikes.get(sym)
        if om:
            # Pick nearest expiry with meaningful OI
            exp_sorted = sorted(om.keys())
            chosen_exp = exp_sorted[0]
            ce_map = om[chosen_exp]["CE"]
            pe_map = om[chosen_exp]["PE"]
            near_exp = chosen_exp
            if ce_map:
                ce_wall = round(float(max(ce_map.items(), key=lambda kv: kv[1])[0]), 2)
            if pe_map:
                pe_wall = round(float(max(pe_map.items(), key=lambda kv: kv[1])[0]), 2)
            tot_ce = sum(ce_map.values())
            tot_pe = sum(pe_map.values())
            if tot_ce > 0:
                pcr = round(tot_pe / tot_ce, 2)

        stocks_out[sym] = {
            "buildup": buildup,
            "short_tag": tag,
            "oi_chg_pct": round(oi_chg_pct, 2),
            "fut_chg_pct": round(fut_chg_pct, 2),
            "total_oi": int(round(tot_oi)),
            "ce_wall": ce_wall,
            "pe_wall": pe_wall,
            "pcr": pcr,
            "expiry": near_exp,
            "bhav_date": bhav_date,
        }

    payload = {
        "bhav_date": bhav_date,
        "source": "NSE F&O UDiFF BhavCopy (EOD)",
        "count": len(stocks_out),
        "stocks": stocks_out,
    }
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(payload, f)
    except Exception:
        pass
    return payload
