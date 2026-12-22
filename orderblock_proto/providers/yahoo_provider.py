"""
Yahoo Finance Data Provider (Zero Fyers Quota Used).
- Uses batched yf.download() across the 218 NSE F&O stocks.
- Caches 50-day daily average move baseline locally per calendar day so repeat
  scans only pull lightweight intraday 5m bars (~5-12 seconds per full refresh!).
"""

from __future__ import annotations

import json
import os
import warnings
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf

from .base import MarketDataProvider

warnings.filterwarnings("ignore")

IST = ZoneInfo("Asia/Kolkata")
CACHE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "cache"))
os.makedirs(CACHE_DIR, exist_ok=True)


def _extract_ticker_df(raw: pd.DataFrame, ticker: str) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        lvl0 = raw.columns.get_level_values(0)
        if ticker not in lvl0:
            return pd.DataFrame()
        df = raw[ticker].copy()
    else:
        df = raw.copy()
    needed = ["Open", "High", "Low", "Close", "Volume"]
    if any(c not in df.columns for c in needed):
        return pd.DataFrame()
    df = df[needed].dropna(subset=["Open", "High", "Low", "Close"]).copy()
    df["Volume"] = df["Volume"].fillna(0.0)
    return df


class YahooProvider(MarketDataProvider):
    name = "yahoo"

    def __init__(self, batch_size: int = 80):
        self.batch_size = batch_size

    def _baseline_cache_path(self) -> str:
        today_str = datetime.now(IST).strftime("%Y-%m-%d")
        return os.path.join(CACHE_DIR, f"yahoo_baseline_{today_str}.json")

    def fetch_daily_avg_moves(self, stocks: list[dict], lookback_days: int = 55) -> dict[str, dict]:
        """
        Compute ~50 calendar-day (~35 trading days) completed average daily move per stock:
          - avg_range: mean(High - Low) in INR points (for Strength = one_dir_move / avg_daily_move)
          - avg_range_pct: mean((High - Low) / Open * 100)
          - prev_close: last completed trading day close (for day % move vs prev close)
        """
        cache_path = self._baseline_cache_path()
        if os.path.exists(cache_path):
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                if len(cached) >= int(len(stocks) * 0.85):
                    return cached
            except Exception:
                pass

        today_ist = datetime.now(IST).date()
        result: dict[str, dict] = {}

        for i in range(0, len(stocks), self.batch_size):
            chunk = stocks[i : i + self.batch_size]
            tickers = [s["yahoo"] for s in chunk]
            raw = yf.download(
                tickers,
                period=f"{lookback_days}d",
                interval="1d",
                group_by="ticker",
                auto_adjust=True,
                progress=False,
                threads=True,
            )
            for s in chunk:
                df = _extract_ticker_df(raw, s["yahoo"])
                if df.empty:
                    continue
                idx_dt = pd.to_datetime(df.index)
                if idx_dt.tz is not None:
                    idx_dates = idx_dt.tz_convert(IST).date
                else:
                    idx_dates = idx_dt.date
                df["_d"] = idx_dates
                # Strictly exclude today's incomplete session from historical baseline
                completed = df[df["_d"] < today_ist]
                if len(completed) < 5:
                    completed = df
                ranges = (completed["High"] - completed["Low"]).replace(0, np.nan).dropna()
                if ranges.empty:
                    continue
                avg_range = float(ranges.tail(35).mean())
                avg_pct = float(((completed["High"] - completed["Low"]) / completed["Open"].replace(0, np.nan) * 100.0).dropna().tail(35).mean())
                prev_close = float(completed["Close"].iloc[-1])
                result[s["symbol"]] = {
                    "avg_range": round(avg_range, 4),
                    "avg_range_pct": round(avg_pct, 4),
                    "prev_close": round(prev_close, 4),
                    "prev_date": str(completed["_d"].iloc[-1]),
                }

        try:
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(result, f)
        except Exception:
            pass
        return result

    def fetch_intraday_5m(self, stocks: list[dict]) -> dict[str, pd.DataFrame]:
        """Download latest 5d of 5m candles in batches, converted cleanly to IST."""
        out: dict[str, pd.DataFrame] = {}
        for i in range(0, len(stocks), self.batch_size):
            chunk = stocks[i : i + self.batch_size]
            tickers = [s["yahoo"] for s in chunk]
            raw = yf.download(
                tickers,
                period="5d",
                interval="5m",
                group_by="ticker",
                auto_adjust=False,
                progress=False,
                threads=True,
            )
            for s in chunk:
                df = _extract_ticker_df(raw, s["yahoo"])
                if df.empty:
                    continue
                idx = pd.to_datetime(df.index)
                if idx.tz is None:
                    idx = idx.tz_localize("UTC").tz_convert(IST)
                else:
                    idx = idx.tz_convert(IST)
                df.index = idx
                df = df[~df.index.duplicated(keep="last")].sort_index()
                out[s["symbol"]] = df
        return out
