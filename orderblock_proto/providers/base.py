"""Abstract data provider interface so Yahoo -> Fyers is a 1-line switch."""

from __future__ import annotations

from abc import ABC, abstractmethod
import pandas as pd


class MarketDataProvider(ABC):
    name: str = "base"

    @abstractmethod
    def fetch_daily_avg_moves(self, stocks: list[dict], lookback_days: int = 55) -> dict[str, float]:
        """Return {symbol: avg_daily_range_pct_or_pts} using completed sessions (~50 calendar days)."""

    @abstractmethod
    def fetch_intraday_5m(self, stocks: list[dict]) -> dict[str, pd.DataFrame]:
        """
        Return {symbol: DataFrame} with IST tz-aware or naive IST DatetimeIndex
        and columns ['Open', 'High', 'Low', 'Close', 'Volume'] of 5m candles
        covering at least the latest 2 trading sessions (for prior swing/gap context).
        """
