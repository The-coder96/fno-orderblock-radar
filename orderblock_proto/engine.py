"""
OrderBlock Scanner Engine (Exact Methodology Match)
===================================================
Implements:
  1. 09:20 IST reset logic (excludes opening 5m auction bar 09:15-09:20 from strength ranking
     once candles after 09:20 exist; gracefully displays latest completed session on weekends/holidays).
  2. Strength Formula (published on order-block.com/disclosures):
       strength = today's one-directional move from session Open / avg_daily_range_50d
       2x Chop Filter: counts only if primary_side_dist > 2.0 * opposite_side_dist, else 0.
  3. Event-Risk Amber Flag: abnormal drop <= -3.5x avg_daily_range -> no levels generated.
  4. Funnel: 218 F&O -> Top 20 Bullish + Top 20 Bearish contenders -> Top 3 Picks per side
     (max 2 picks from the same sector).
  5. Sector Flow ("Market X-Ray"): avg % move + constituent direction cells per sector.
  6. Finished 5m Order Block & Price-Liquidity Detector:
       - Active OB = last opposite finished 5m candle before impulsive breakout of
         first 15m opening range OR prior 6-bar swing high/low.
       - Bullish: Z = OB High (entry retest), S1 = OB Low (invalidation),
                  R1 / R2 = untested swing highs / day high / prior session high.
       - Bearish: Z = OB Low (entry retest), R1 = OB High (invalidation),
                  S1 / S2 = untested swing lows / day low / prior session low.
       - Deeper amber dotted reaction levels: S2-S4 (bullish) / R2-R4 (bearish)
         from prior swing points, session open, and unfilled gap from previous close.
       - Session VWAP, RISK %, R:R ratio, and earlier-session OB boxes.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

IST = ZoneInfo("Asia/Kolkata")


def _safe_float(v, default=0.0) -> float:
    try:
        x = float(v)
        return x if np.isfinite(x) else default
    except Exception:
        return default


def _compute_vwap(df: pd.DataFrame) -> pd.Series:
    tp = (df["High"] + df["Low"] + df["Close"]) / 3.0
    vol = df["Volume"].fillna(0.0).clip(lower=0.0)
    cum_vol = vol.cumsum()
    if (cum_vol > 0).any():
        return (tp * vol).cumsum() / cum_vol.replace(0.0, np.nan)
    return tp.expanding().mean()


def _find_swing_levels(df: pd.DataFrame, side: str, ref_price: float, lookback: int = 2) -> list[float]:
    """Identify pivot swing highs (for bullish targets) or swing lows (for bearish targets)."""
    n = len(df)
    if n < lookback * 2 + 1:
        return []
    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)
    levels = []
    for i in range(lookback, n - lookback):
        if side == "above":
            if highs[i] == highs[i - lookback : i + lookback + 1].max() and highs[i] > ref_price * 1.0005:
                levels.append(float(highs[i]))
        else:
            if lows[i] == lows[i - lookback : i + lookback + 1].min() and lows[i] < ref_price * 0.9995:
                levels.append(float(lows[i]))
    # Deduplicate levels closer than 0.15%
    levels = sorted(set(levels), reverse=(side == "below"))
    dedup: list[float] = []
    for lv in levels:
        if not dedup or abs(lv - dedup[-1]) / max(ref_price, 1.0) >= 0.0015:
            dedup.append(lv)
    return dedup


def detect_order_blocks_5m(
    today_df: pd.DataFrame,
    prev_df: pd.DataFrame,
    side: str,
    prev_close: float,
    day_open: float,
) -> dict:
    """
    Detect finished 5m Order Block setups for a single stock on the active session.
    Uses only completed bars (if market live and last bar is < 5 min old, caller trims it).
    """
    if today_df.empty or len(today_df) < 4:
        return {"has_ob": False, "ob_list": [], "active": None, "reaction_levels": [], "candles": []}

    vwap_ser = _compute_vwap(today_df)
    o = today_df["Open"].to_numpy(dtype=float)
    h = today_df["High"].to_numpy(dtype=float)
    l = today_df["Low"].to_numpy(dtype=float)
    c = today_df["Close"].to_numpy(dtype=float)
    ts_list = today_df.index

    # Opening 15m range (first 3 bars: 09:15, 09:20, 09:25)
    orb_high = float(h[: min(3, len(h))].max())
    orb_low = float(l[: min(3, len(l))].min())
    ltp = float(c[-1])
    day_high = float(h.max())
    day_low = float(l.min())

    # Candle body/range baseline for forceful displacement check
    ranges = np.maximum(h - l, 1e-6)
    avg_bar_rng = float(np.median(ranges))

    ob_list: list[dict] = []
    last_ob_idx = -99

    for i in range(3, len(today_df)):
        # Previous swing high/low strictly prior to bar i (last 8 bars)
        win_start = max(0, i - 8)
        prior_sw_high = float(h[win_start:i].max())
        prior_sw_low = float(l[win_start:i].min())
        body = abs(c[i] - o[i])
        is_impulsive = (body >= avg_bar_rng * 0.9) or (ranges[i] >= avg_bar_rng * 1.35)

        if side == "bullish":
            broke_struct = (c[i] > prior_sw_high) or (c[i] > orb_high and c[i - 1] <= orb_high)
            if c[i] > o[i] and is_impulsive and broke_struct and (i - last_ob_idx >= 3):
                # Last bearish (opposite) 5m candle within prior 4 bars
                ob_idx = None
                for k in range(i - 1, max(-1, i - 5), -1):
                    if c[k] <= o[k]:
                        ob_idx = k
                        break
                if ob_idx is None:
                    ob_idx = i - 1
                ob_low = float(l[ob_idx])
                ob_high = float(h[ob_idx])
                if ob_high <= ob_low:
                    continue
                ob_list.append(
                    {
                        "side": "bullish",
                        "bar_idx": ob_idx,
                        "time": int(ts_list[ob_idx].timestamp()),
                        "time_str": ts_list[ob_idx].strftime("%H:%M"),
                        "low": round(ob_low, 2),
                        "high": round(ob_high, 2),
                        "break_time_str": ts_list[i].strftime("%H:%M"),
                        "mitigated": bool((l[i + 1 :] < ob_low).any()) if i + 1 < len(today_df) else False,
                    }
                )
                last_ob_idx = i
        else:
            broke_struct = (c[i] < prior_sw_low) or (c[i] < orb_low and c[i - 1] >= orb_low)
            if c[i] < o[i] and is_impulsive and broke_struct and (i - last_ob_idx >= 3):
                # Last bullish (opposite) 5m candle within prior 4 bars
                ob_idx = None
                for k in range(i - 1, max(-1, i - 5), -1):
                    if c[k] >= o[k]:
                        ob_idx = k
                        break
                if ob_idx is None:
                    ob_idx = i - 1
                ob_low = float(l[ob_idx])
                ob_high = float(h[ob_idx])
                if ob_high <= ob_low:
                    continue
                ob_list.append(
                    {
                        "side": "bearish",
                        "bar_idx": ob_idx,
                        "time": int(ts_list[ob_idx].timestamp()),
                        "time_str": ts_list[ob_idx].strftime("%H:%M"),
                        "low": round(ob_low, 2),
                        "high": round(ob_high, 2),
                        "break_time_str": ts_list[i].strftime("%H:%M"),
                        "mitigated": bool((h[i + 1 :] > ob_high).any()) if i + 1 < len(today_df) else False,
                    }
                )
                last_ob_idx = i

    # Prefer latest unmitigated OB; else latest OB
    active_ob = None
    unmitigated = [x for x in ob_list if not x["mitigated"]]
    if unmitigated:
        active_ob = unmitigated[-1]
    elif ob_list:
        active_ob = ob_list[-1]
    else:
        # Fallback clean zone around opening 15m anchor so strong directional trends still render a reference band
        if side == "bullish":
            ob_idx = int(np.argmin(l[: min(6, len(l))]))
        else:
            ob_idx = int(np.argmax(h[: min(6, len(h))]))
        active_ob = {
            "side": side,
            "bar_idx": ob_idx,
            "time": int(ts_list[ob_idx].timestamp()),
            "time_str": ts_list[ob_idx].strftime("%H:%M"),
            "low": round(float(l[ob_idx]), 2),
            "high": round(float(h[ob_idx]), 2),
            "break_time_str": ts_list[min(ob_idx + 1, len(ts_list) - 1)].strftime("%H:%M"),
            "mitigated": False,
            "is_anchor": True,
        }
        ob_list.append(active_ob)

    # Combine prior session + today for deeper reaction levels; prioritize TODAY's intraday swings for R1/R2 & S1/S2
    ctx_df = pd.concat([prev_df.tail(75), today_df]) if not prev_df.empty else today_df
    prev_high = float(prev_df["High"].max()) if not prev_df.empty else 0.0
    prev_low = float(prev_df["Low"].min()) if not prev_df.empty else 0.0

    # Small institutional execution buffer (~0.06% of price, min 0.10) like OB High + buf / OB Low - buf
    ob_buf = max(0.10, round(active_ob["high"] * 0.0006, 2))

    # Calculate Entry Z, Stop, Targets (R1/R2 or S1/S2), Risk %, R:R, and S2-S4 / R2-R4
    if side == "bullish":
        z_entry = round(active_ob["high"] + ob_buf, 2)
        stop_lv = round(active_ob["low"] - ob_buf, 2)
        risk_pts = max(z_entry - stop_lv, max(z_entry * 0.001, 0.05))
        risk_pct = (risk_pts / max(z_entry, 1e-6)) * 100.0

        # Prioritize TODAY's intraday swing highs + day high first
        today_up = _find_swing_levels(today_df, "above", z_entry, lookback=2)
        if day_high > z_entry * 1.001:
            today_up.append(day_high)
        today_up = sorted(set(round(x, 2) for x in today_up))

        if len(today_up) < 2:
            ctx_up = _find_swing_levels(ctx_df, "above", z_entry, lookback=2)
            if prev_high > z_entry * 1.001:
                ctx_up.append(prev_high)
            cands_up = sorted(set(today_up + [round(x, 2) for x in ctx_up]))
        else:
            cands_up = today_up

        r1 = cands_up[0] if len(cands_up) >= 1 else round(z_entry + risk_pts * 1.5, 2)
        r2_cands = [x for x in cands_up if x > r1 + risk_pts * 0.4]
        r2 = r2_cands[0] if r2_cands else round(max(r1, z_entry) + risk_pts * 1.5, 2)
        rr = (r2 - z_entry) / risk_pts

        # Deeper reaction levels behind the setup (S2, S3, S4): earlier OB levels first, then swings/refs
        earlier_ob_dn = [float(ob["low"]) for ob in ob_list if ob is not active_ob and ob["low"] < stop_lv * 0.999]
        cands_dn = earlier_ob_dn + _find_swing_levels(ctx_df, "below", stop_lv, lookback=2)
        for ref in [day_open, prev_close, prev_low, day_low]:
            if 0 < ref < stop_lv * 0.999:
                cands_dn.append(ref)
        cands_dn = sorted(set(round(x, 2) for x in cands_dn), reverse=True)
        dedup_dn: list[float] = []
        for lv in cands_dn:
            if not dedup_dn or abs(lv - dedup_dn[-1]) / max(ltp, 1.0) >= 0.002:
                dedup_dn.append(lv)
        reaction = [{"label": f"S{k+2}", "price": p} for k, p in enumerate(dedup_dn[:3])]

        levels = {
            "zone_low": round(active_ob["low"], 2),
            "zone_high": round(active_ob["high"], 2),
            "z_entry": z_entry,
            "stop_label": "S1",
            "stop_price": stop_lv,
            "t1_label": "R1",
            "t1_price": round(r1, 2),
            "t2_label": "R2",
            "t2_price": round(r2, 2),
            "risk_pct": round(risk_pct, 2),
            "rr": round(float(np.clip(rr, 0.2, 12.0)), 1),
        }
    else:
        z_entry = round(active_ob["low"] - ob_buf, 2)
        stop_lv = round(active_ob["high"] + ob_buf, 2)
        risk_pts = max(stop_lv - z_entry, max(z_entry * 0.001, 0.05))
        risk_pct = (risk_pts / max(z_entry, 1e-6)) * 100.0

        # Prioritize TODAY's intraday swing lows + day low first
        today_dn = _find_swing_levels(today_df, "below", z_entry, lookback=2)
        if 0 < day_low < z_entry * 0.999:
            today_dn.append(day_low)
        today_dn = sorted(set(round(x, 2) for x in today_dn), reverse=True)

        if len(today_dn) < 2:
            ctx_dn = _find_swing_levels(ctx_df, "below", z_entry, lookback=2)
            if 0 < prev_low < z_entry * 0.999:
                ctx_dn.append(prev_low)
            cands_dn = sorted(set(today_dn + [round(x, 2) for x in ctx_dn]), reverse=True)
        else:
            cands_dn = today_dn

        s1 = cands_dn[0] if len(cands_dn) >= 1 else round(z_entry - risk_pts * 1.5, 2)
        s2_cands = [x for x in cands_dn if x < s1 - risk_pts * 0.4]
        s2 = s2_cands[0] if s2_cands else round(min(s1, z_entry) - risk_pts * 1.5, 2)
        rr = (z_entry - s2) / risk_pts

        # Deeper reaction levels behind bearish setup (R2, R3, R4): earlier OB levels first, then swings/refs
        earlier_ob_up = [float(ob["high"]) for ob in ob_list if ob is not active_ob and ob["high"] > stop_lv * 1.001]
        cands_up = earlier_ob_up + _find_swing_levels(ctx_df, "above", stop_lv, lookback=2)
        for ref in [day_open, prev_close, prev_high, day_high]:
            if ref > stop_lv * 1.001:
                cands_up.append(ref)
        cands_up = sorted(set(round(x, 2) for x in cands_up))
        dedup_up: list[float] = []
        for lv in cands_up:
            if not dedup_up or abs(lv - dedup_up[-1]) / max(ltp, 1.0) >= 0.002:
                dedup_up.append(lv)
        reaction = [{"label": f"R{k+2}", "price": p} for k, p in enumerate(dedup_up[:3])]

        levels = {
            "zone_low": round(active_ob["low"], 2),
            "zone_high": round(active_ob["high"], 2),
            "z_entry": z_entry,
            "stop_label": "R1",
            "stop_price": stop_lv,
            "t1_label": "S1",
            "t1_price": round(s1, 2),
            "t2_label": "S2",
            "t2_price": round(s2, 2),
            "risk_pct": round(risk_pct, 2),
            "rr": round(float(np.clip(rr, 0.2, 12.0)), 1),
        }

    # Export clean Lightweight Charts JSON candles + VWAP line (today only for crisp 09:15-15:30 view)
    candles_out = []
    vwap_out = []
    for ts, row, vw in zip(ts_list, today_df.itertuples(index=False), vwap_ser.to_numpy(dtype=float)):
        # Lightweight Charts displays UTC epoch as clock time -> shift by +05:30 so axis shows exact IST!
        ist_epoch = int(ts.timestamp()) + 19800
        candles_out.append(
            {
                "time": ist_epoch,
                "open": round(float(row.Open), 2),
                "high": round(float(row.High), 2),
                "low": round(float(row.Low), 2),
                "close": round(float(row.Close), 2),
            }
        )
        if np.isfinite(vw):
            vwap_out.append({"time": ist_epoch, "value": round(float(vw), 2)})

    # Add shifted IST epoch to OB boxes for exact overlay alignment
    ob_boxes = []
    for ob in ob_list:
        ob_boxes.append(
            {
                "time": ob["time"] + 19800,
                "time_str": ob["time_str"],
                "break_time_str": ob["break_time_str"],
                "low": ob["low"],
                "high": ob["high"],
                "side": ob["side"],
                "is_active": ob is active_ob,
                "mitigated": ob.get("mitigated", False),
                "is_anchor": ob.get("is_anchor", False),
            }
        )

    vwap_last_val = round(float(vwap_ser.iloc[-1]), 2) if np.isfinite(vwap_ser.iloc[-1]) else round(ltp, 2)
    vwap_status = "above" if ltp > vwap_last_val else ("below" if ltp < vwap_last_val else "at")

    return {
        "has_ob": True,
        "levels": levels,
        "reaction_levels": reaction,
        "ob_boxes": ob_boxes,
        "candles": candles_out,
        "vwap": vwap_out,
        "vwap_last": vwap_last_val,
        "vwap_status": vwap_status,
    }


def build_board_snapshot(
    stocks: list[dict],
    baselines: dict[str, dict],
    intraday_map: dict[str, pd.DataFrame],
    provider_name: str,
    prev_ranks: dict[str, int] | None = None,
    eod_oi_payload: dict | None = None,
    event_risk_mult: float = 3.5,
) -> dict:
    """Build complete board.json payload matching order-block.com's exact funnel & UI."""
    now_ist = datetime.now(IST)
    # Determine the latest common trading date present across fetched intraday frames
    all_dates = []
    for df in intraday_map.values():
        if not df.empty:
            all_dates.append(df.index.max().date())
    if not all_dates:
        raise RuntimeError("No intraday 5m data returned from provider.")
    session_date = max(all_dates)

    # Market open/live check (NSE 09:15-15:30 IST Mon-Fri)
    is_weekday = now_ist.weekday() < 5
    hm = now_ist.hour * 100 + now_ist.minute
    is_live_hours = is_weekday and (915 <= hm <= 1530) and (session_date == now_ist.date())
    market_status = "LIVE" if is_live_hours else ("CLOSED" if session_date == now_ist.date() else "LAST SESSION")

    rows = []
    today_dfs: dict[str, pd.DataFrame] = {}
    prev_dfs: dict[str, pd.DataFrame] = {}
    eod_oi_map = (eod_oi_payload or {}).get("stocks", {})
    eod_oi_date = (eod_oi_payload or {}).get("bhav_date", "")

    # Track latest bar timestamp
    latest_bar_ts = None

    for meta in stocks:
        sym = meta["symbol"]
        sec = meta["sector"]
        df = intraday_map.get(sym)
        base = baselines.get(sym)
        if df is None or df.empty or base is None:
            continue

        avg_range = _safe_float(base.get("avg_range"), 0.0)
        if avg_range <= 0:
            continue

        df_dates = df.index.date
        tdf = df[df_dates == session_date].copy()
        if tdf.empty:
            continue
        pdf = df[df_dates < session_date].copy()

        # Track latest bar timestamp
        bar_max = tdf.index.max()
        if latest_bar_ts is None or bar_max > latest_bar_ts:
            latest_bar_ts = bar_max

        # Drop unfinished forming bar strictly for OB detection when live
        tdf_closed = tdf.copy()
        if is_live_hours and len(tdf_closed) > 1:
            age_sec = (now_ist - tdf_closed.index[-1]).total_seconds()
            if age_sec < 300:
                tdf_closed = tdf_closed.iloc[:-1]

        today_dfs[sym] = tdf_closed if len(tdf_closed) >= 4 else tdf
        prev_dfs[sym] = pdf

        # Previous close strictly prior to session_date (from intraday prev session if present, else daily baseline)
        prev_close = float(pdf["Close"].iloc[-1]) if not pdf.empty else _safe_float(base.get("prev_close"), float(tdf["Open"].iloc[0]))
        day_open = float(tdf["Open"].iloc[0])
        ltp = float(tdf["Close"].iloc[-1])

        # Opening reset (~09:20): use bars >= 09:20 when available to filter opening auction wick
        tdf_post920 = tdf[(tdf.index.hour > 9) | ((tdf.index.hour == 9) & (tdf.index.minute >= 20))]
        calc_df = tdf_post920 if len(tdf_post920) >= 1 else tdf
        ref_open = float(calc_df["Open"].iloc[0])

        day_high = float(calc_df["High"].max())
        day_low = float(calc_df["Low"].min())

        # Distances on each side of open
        up_dist = max(0.0, day_high - ref_open)
        dn_dist = max(0.0, ref_open - day_low)
        move_from_open = ltp - ref_open

        # Day % move vs prev close (for dot plot & board display)
        chg_pts = ltp - prev_close
        chg_pct = (chg_pts / max(prev_close, 1e-6)) * 100.0
        open_chg_pct = (move_from_open / max(ref_open, 1e-6)) * 100.0

        # One-Directional Strength Formula (order-block.com/disclosures):
        # Move counts only if distance on primary side > 2.0 * distance on opposite side; else 0!
        if move_from_open > 0:
            clean_dir = up_dist > (2.0 * max(dn_dist, 1e-6))
            raw_strength = (move_from_open / avg_range) if clean_dir else 0.0
            side_hint = "bullish"
        elif move_from_open < 0:
            clean_dir = dn_dist > (2.0 * max(up_dist, 1e-6))
            raw_strength = (abs(move_from_open) / avg_range) if clean_dir else 0.0
            side_hint = "bearish"
        else:
            clean_dir = False
            raw_strength = 0.0
            side_hint = "flat"

        # Event-Risk Amber Flag: abnormal fall <= -3.5x average daily move -> NO levels!
        signed_move_ratio = (chg_pts / avg_range)
        is_event_risk = signed_move_ratio <= -event_risk_mult

        # Mini sparkline (normalized close path, max 24 points) + intraday % curve from prev_close (for flow canvas)
        closes_arr = tdf["Close"].to_numpy(dtype=float)
        if len(closes_arr) > 24:
            idxs = np.linspace(0, len(closes_arr) - 1, 24).astype(int)
            spark = [round(float(closes_arr[i]), 2) for i in idxs]
        else:
            spark = [round(float(x), 2) for x in closes_arr]

        # Normalized 20-step intraday % curve vs session Open for spaghetti flow graph
        if len(closes_arr) > 20:
            c_idxs = np.linspace(0, len(closes_arr) - 1, 20).astype(int)
            curve_pts = [round(float((closes_arr[i] / max(ref_open, 1e-6) - 1.0) * 100.0), 2) for i in c_idxs]
        else:
            curve_pts = [round(float((x / max(ref_open, 1e-6) - 1.0) * 100.0), 2) for x in closes_arr]
        time_labels = [tdf.index[0].strftime("%H:%M"), tdf.index[-1].strftime("%H:%M")]

        rows.append(
            {
                "symbol": sym,
                "sector": sec,
                "ltp": round(ltp, 2),
                "open": round(day_open, 2),
                "prev_close": round(prev_close, 2),
                "chg_pts": round(chg_pts, 2),
                "chg_pct": round(chg_pct, 2),
                "open_chg_pct": round(open_chg_pct, 2),
                "avg_range": round(avg_range, 2),
                "side": side_hint,
                "clean_dir": bool(clean_dir),
                "raw_strength": round(float(raw_strength), 3),
                "dir_ratio": round(float(min(99.0, (up_dist / max(dn_dist, 0.05)) if move_from_open >= 0 else (dn_dist / max(up_dist, 0.05)))), 1),
                "event_risk": bool(is_event_risk),
                "spark": spark,
                "_curve": curve_pts,
                "_tlabels": time_labels,
                "pick_rule": "",
                "is_pick": False,
                "pick_rank": 0,
                "score_100": 0,
                "rank_in_side": 0,
                "rank_pct": 50.0,
                "rank_delta": 0,
                "eod_oi": eod_oi_map.get(sym),
            }
        )

    # Normalize score 0-100 across clean movers so badges match OrderBlock style cleanly
    all_raw = [r["raw_strength"] for r in rows if r["raw_strength"] > 0]
    p99 = float(np.percentile(all_raw, 98)) if all_raw else 1.5
    p99 = max(p99, 0.8)
    for r in rows:
        if r["raw_strength"] > 0:
            r["score_100"] = int(np.clip(round((r["raw_strength"] / p99) * 95.0), 1, 99))
        else:
            r["score_100"] = 0

    # Bullish & Bearish boards (sorted strictly by clean one-directional strength, then |open_chg_pct|)
    bull_all = sorted(
        [r for r in rows if r["side"] == "bullish"],
        key=lambda x: (x["clean_dir"], x["raw_strength"], x["open_chg_pct"]),
        reverse=True,
    )
    bear_all = sorted(
        [r for r in rows if r["side"] == "bearish"],
        key=lambda x: (x["clean_dir"], x["raw_strength"], -x["open_chg_pct"]),
        reverse=True,
    )

    n_bull = len(bull_all)
    n_bear = len(bear_all)
    total_n = len(rows)

    # Assign ranks, percentiles, deltas, and Top-3 Picks (max 2 picks per sector, no event-risk!)
    def _assign_picks(side_list: list[dict], side_label: str):
        sec_used: dict[str, int] = {}
        pick_cnt = 0
        for idx, r in enumerate(side_list, start=1):
            r["rank_in_side"] = idx
            if side_label == "BULLISH":
                r["rank_pct"] = round((1.0 - (idx - 1) / max(total_n, 1)) * 100.0, 1)
            else:
                r["rank_pct"] = round(((idx - 1) / max(total_n, 1)) * 100.0, 1)
            if prev_ranks and r["symbol"] in prev_ranks:
                r["rank_delta"] = prev_ranks[r["symbol"]] - idx

            if r["event_risk"]:
                r["pick_rule"] = "EVENT RISK · no levels"
            elif not r["clean_dir"]:
                r["pick_rule"] = "FILTERED · two-way chop (<2x)"
            elif pick_cnt < 3:
                if sec_used.get(r["sector"], 0) < 2:
                    pick_cnt += 1
                    sec_used[r["sector"]] = sec_used.get(r["sector"], 0) + 1
                    r["is_pick"] = True
                    r["pick_rank"] = pick_cnt
                    r["pick_rule"] = f"PICK · {side_label} #{pick_cnt}"
                else:
                    r["pick_rule"] = "NOT PICKED · sector cap (max 2)"
            else:
                r["pick_rule"] = "NOT PICKED · outside top 3"

    _assign_picks(bull_all, "BULLISH")
    _assign_picks(bear_all, "BEARISH")

    bull_top20 = bull_all[:20]
    bear_top20 = bear_all[:20]
    contender_syms = {r["symbol"] for r in bull_top20 + bear_top20}
    pick_syms = {r["symbol"] for r in bull_top20 + bear_top20 if r["is_pick"]}

    # Build Sector Flow ("Market X-Ray")
    sec_buckets: dict[str, list[dict]] = {}
    for r in rows:
        sec_buckets.setdefault(r["sector"], []).append(r)

    sectors_out = []
    for sec, items in sec_buckets.items():
        if sec == "OTHER" and len(items) < 3:
            continue
        avg_chg = float(np.mean([x["chg_pct"] for x in items]))
        avg_str = float(np.mean([x["raw_strength"] * (1 if x["side"] == "bullish" else -1) for x in items]))
        items_sorted = sorted(items, key=lambda x: x["chg_pct"], reverse=True)
        sectors_out.append(
            {
                "sector": sec,
                "count": len(items),
                "bull_count": sum(1 for x in items if x["chg_pct"] > 0),
                "bear_count": sum(1 for x in items if x["chg_pct"] < 0),
                "avg_chg_pct": round(avg_chg, 2),
                "avg_strength": round(avg_str, 2),
                "cells": [
                    {"symbol": x["symbol"], "chg_pct": x["chg_pct"], "is_pick": x["is_pick"], "event_risk": x["event_risk"]}
                    for x in items_sorted
                ],
            }
        )
    sectors_out.sort(key=lambda x: x["avg_chg_pct"], reverse=True)
    named_sectors = [s for s in sectors_out if s["sector"] != "OTHER"]
    leading_sec = named_sectors[0] if named_sectors else (sectors_out[0] if sectors_out else None)
    lagging_sec = named_sectors[-1] if named_sectors else (sectors_out[-1] if sectors_out else None)

    # Compute 5m Order Block & Liquidity details for Top 20 Bullish + Top 20 Bearish contenders
    details: dict[str, dict] = {}
    for r in bull_top20 + bear_top20:
        sym = r["symbol"]
        if r["event_risk"]:
            # Event risk stocks get NO levels at all (matches order-block.com rule!)
            ob_data = detect_order_blocks_5m(today_dfs[sym], prev_dfs[sym], r["side"], r["prev_close"], r["open"])
            details[sym] = {
                "event_risk": True,
                "has_ob": False,
                "levels": None,
                "reaction_levels": [],
                "ob_boxes": [],
                "candles": ob_data["candles"],
                "vwap": ob_data["vwap"],
                "vwap_last": ob_data.get("vwap_last", r["ltp"]),
            }
        else:
            ob_data = detect_order_blocks_5m(today_dfs[sym], prev_dfs[sym], r["side"], r["prev_close"], r["open"])
            details[sym] = {"event_risk": False, **ob_data}
            if ob_data.get("levels"):
                r["z_entry"] = ob_data["levels"]["z_entry"]
                r["stop_price"] = ob_data["levels"]["stop_price"]
                r["t2_price"] = ob_data["levels"]["t2_price"]
                r["risk_pct"] = ob_data["levels"]["risk_pct"]
                r["rr"] = ob_data["levels"]["rr"]

    # Dot plot & spaghetti flow payload across ALL F&O stocks
    dots = [
        {
            "symbol": r["symbol"],
            "sector": r["sector"],
            "chg_pct": r["chg_pct"],
            "open_chg_pct": r["open_chg_pct"],
            "side": r["side"],
            "score_100": r["score_100"],
            "is_contender": r["symbol"] in contender_syms,
            "is_pick": r["symbol"] in pick_syms,
            "event_risk": r["event_risk"],
            "clean_dir": r["clean_dir"],
            "curve": r["_curve"],
        }
        for r in rows
    ]
    # Strip internal keys from rows before JSON output
    for r in rows:
        r.pop("_curve", None)
        r.pop("_tlabels", None)

    # Save rank memory for next cycle's rank-delta badges
    next_ranks = {r["symbol"]: r["rank_in_side"] for r in bull_top20 + bear_top20}

    return {
        "meta": {
            "provider": provider_name.upper(),
            "session_date": str(session_date),
            "latest_bar_ist": latest_bar_ts.strftime("%H:%M IST") if latest_bar_ts is not None else "",
            "generated_at_ist": now_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
            "market_status": market_status,
            "total_stocks": total_n,
            "bull_count": sum(1 for r in rows if r["chg_pct"] > 0),
            "bear_count": sum(1 for r in rows if r["chg_pct"] < 0),
            "flat_count": sum(1 for r in rows if r["chg_pct"] == 0),
            "clean_bull_count": sum(1 for r in bull_all if r["clean_dir"]),
            "clean_bear_count": sum(1 for r in bear_all if r["clean_dir"]),
            "event_risk_count": sum(1 for r in rows if r["event_risk"]),
            "contenders_count": len(contender_syms),
            "picks_count": len(pick_syms),
            "side_bull_total": n_bull,
            "side_bear_total": n_bear,
            "leading_sector": leading_sec,
            "lagging_sector": lagging_sec,
            "has_oi": bool(eod_oi_map),
            "oi_mode": "EOD_BHAVCOPY" if eod_oi_map else "NONE",
            "oi_date": eod_oi_date,
        },
        "dots": dots,
        "sectors": sectors_out,
        "bullish": bull_top20,
        "bearish": bear_top20,
        "details": details,
        "_next_ranks": next_ranks,
    }
