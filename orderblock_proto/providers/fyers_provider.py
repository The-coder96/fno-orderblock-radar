"""
Rate-Limited Fyers API v3 Provider (STANDBY — Disabled by default during Yahoo prototype).

Safety Guarantees for Fyers Standard (Free) Plan (shared across all user projects):
  - NEVER shares env var names with your existing RRG workflow (`OB_FYERS_*` prefix).
  - Hard throttle: <= 2 req/sec, <= 20 req/min (Fyers Standard limit is 50/min; 3 strikes = day ban).
  - Hard daily stop: 500 Data API calls/day max (leaves 4,500/day free for your 6 other projects!).
  - Uses batched Quotes (50 symbols/call = 5 calls per full 218-stock scan).
  - Aborts immediately on HTTP -429 instead of retrying.
  - Builds 5m OHLCV candles in memory from polled quotes; only backfills morning history once on start.
  - Uses YahooProvider as a free 0-call baseline source for 50D average daily range!

When ready to switch to Fyers Prime (Rs.499/mo: 500 req/min, 5L req/day, 1,000 syms/quote):
  set OB_FYERS_PLAN=prime to unlock 1-call quotes and 1-minute live cadence.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from .base import MarketDataProvider
from .yahoo_provider import YahooProvider

IST = ZoneInfo("Asia/Kolkata")
CACHE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "cache"))
os.makedirs(CACHE_DIR, exist_ok=True)


class FyersRateGuard:
    """Strict local rate-limiter with persistent daily call counter."""

    def __init__(self, max_per_sec: int = 2, max_per_min: int = 20, max_per_day: int = 500):
        self.max_per_sec = max_per_sec
        self.max_per_min = max_per_min
        self.max_per_day = max_per_day
        self._last_ts = 0.0
        self._min_window: list[float] = []
        self._counter_path = os.path.join(
            CACHE_DIR, f"fyers_quota_{datetime.now(IST).strftime('%Y-%m-%d')}.json"
        )
        self.daily_calls = self._load_daily_count()

    def _load_daily_count(self) -> int:
        if os.path.exists(self._counter_path):
            try:
                return int(json.load(open(self._counter_path)).get("calls", 0))
            except Exception:
                return 0
        return 0

    def _save_daily_count(self):
        try:
            with open(self._counter_path, "w") as f:
                json.dump({"calls": self.daily_calls}, f)
        except Exception:
            pass

    def acquire(self):
        if self.daily_calls >= self.max_per_day:
            raise RuntimeError(
                f"FyersRateGuard hard daily cap reached ({self.daily_calls}/{self.max_per_day}). "
                "Stopping to protect your other Fyers projects!"
            )
        now = time.time()
        self._min_window = [t for t in self._min_window if now - t < 60.0]
        if len(self._min_window) >= self.max_per_min:
            wait = 60.0 - (now - self._min_window[0]) + 0.2
            if wait > 0:
                time.sleep(wait)
        dt = time.time() - self._last_ts
        min_gap = 1.0 / float(self.max_per_sec)
        if dt < min_gap:
            time.sleep(min_gap - dt)
        self._last_ts = time.time()
        self._min_window.append(self._last_ts)
        self.daily_calls += 1
        self._save_daily_count()


class FyersProvider(MarketDataProvider):
    name = "fyers"

    def __init__(self):
        self.plan = os.environ.get("OB_FYERS_PLAN", "standard").strip().lower()
        self.batch_size = 1000 if self.plan == "prime" else 50
        max_day = 50000 if self.plan == "prime" else int(os.environ.get("OB_FYERS_MAX_DAY", "500"))
        max_min = 120 if self.plan == "prime" else 20
        self.guard = FyersRateGuard(max_per_sec=2, max_per_min=max_min, max_per_day=max_day)
        self._client = None
        self._yahoo_baseline = YahooProvider()
        self._bars_5m: dict[str, pd.DataFrame] = {}

    def _get_client(self):
        if self._client is not None:
            return self._client
        from fyers_apiv3 import fyersModel

        client_id = os.environ.get("OB_FYERS_APP_ID", "").strip()
        access_token = os.environ.get("OB_FYERS_ACCESS_TOKEN", "").strip()
        if not client_id or not access_token:
            raise RuntimeError(
                "Missing OB_FYERS_APP_ID / OB_FYERS_ACCESS_TOKEN. "
                "Use separate credentials from your RRG project, or run with --provider yahoo."
            )
        self._client = fyersModel.FyersModel(
            client_id=client_id, is_async=False, token=access_token, log_path=""
        )
        return self._client

    def fetch_daily_avg_moves(self, stocks: list[dict], lookback_days: int = 55) -> dict[str, dict]:
        # Save 218 Fyers Data API calls/day by pulling completed 50D baseline from Yahoo!
        return self._yahoo_baseline.fetch_daily_avg_moves(stocks, lookback_days=lookback_days)

    def fetch_quotes_snapshot(self, stocks: list[dict]) -> dict[str, dict]:
        """Batch quotes (5 calls cover 218 stocks on Standard; 1 call on Prime)."""
        client = self._get_client()
        out: dict[str, dict] = {}
        for i in range(0, len(stocks), self.batch_size):
            chunk = stocks[i : i + self.batch_size]
            symbols_str = ",".join(s["fyers"] for s in chunk)
            self.guard.acquire()
            resp = client.quotes(data={"symbols": symbols_str})
            if not isinstance(resp, dict) or resp.get("code") == -429:
                raise RuntimeError(f"Fyers quotes rate-limited or failed — aborting immediately: {resp}")
            for item in resp.get("d", []):
                v = item.get("v", {})
                sym_full = item.get("n", "")
                sym = sym_full.replace("NSE:", "").replace("-EQ", "")
                out[sym] = {
                    "open": float(v.get("open_price", 0.0)),
                    "high": float(v.get("high_price", 0.0)),
                    "low": float(v.get("low_price", 0.0)),
                    "ltp": float(v.get("lp", 0.0)),
                    "prev_close": float(v.get("prev_close_price", 0.0)),
                    "volume": float(v.get("volume", 0.0)),
                }
        return out

    def fetch_intraday_5m(self, stocks: list[dict]) -> dict[str, pd.DataFrame]:
        """
        Update in-memory 5m candles from batched quotes (only 5 calls per cycle).
        Falls back to a one-time Yahoo 5m seed when cold-started mid-session so we
        don't burn 218 Fyers history() calls on the Standard Free plan.
        """
        if not self._bars_5m:
            # Cold start: seed morning/prior-day 5m history from Yahoo (0 Fyers history calls!)
            self._bars_5m = self._yahoo_baseline.fetch_intraday_5m(stocks)

        quotes = self.fetch_quotes_snapshot(stocks)
        now = datetime.now(IST)
        bucket_min = (now.minute // 5) * 5
        bucket_ts = pd.Timestamp(now.replace(minute=bucket_min, second=0, microsecond=0))

        for sym, q in quotes.items():
            ltp = q["ltp"]
            if ltp <= 0:
                continue
            df = self._bars_5m.get(sym)
            if df is None or df.empty:
                self._bars_5m[sym] = pd.DataFrame(
                    [{"Open": ltp, "High": ltp, "Low": ltp, "Close": ltp, "Volume": q["volume"]}],
                    index=[bucket_ts],
                )
            elif bucket_ts in df.index:
                df.loc[bucket_ts, "High"] = max(float(df.loc[bucket_ts, "High"]), ltp)
                df.loc[bucket_ts, "Low"] = min(float(df.loc[bucket_ts, "Low"]), ltp)
                df.loc[bucket_ts, "Close"] = ltp
            else:
                new_row = pd.DataFrame(
                    [{"Open": ltp, "High": ltp, "Low": ltp, "Close": ltp, "Volume": 0.0}],
                    index=[bucket_ts],
                )
                self._bars_5m[sym] = pd.concat([df, new_row]).sort_index()
        return self._bars_5m
