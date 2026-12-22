"""
OrderBlock Prototype Scanner Runner
===================================
Runs on Yahoo Finance by default (0 Fyers calls!).
Outputs dashboard/data/board.json for local preview AND optionally pushes the
exact same JSON to a Cloudflare Worker + KV endpoint (`--push-url` / env vars).

Usage:
  python orderblock_proto/scanner.py --once
  python orderblock_proto/scanner.py --loop --interval 300
  python orderblock_proto/scanner.py --provider fyers --loop --interval 600
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

PROTO_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROTO_DIR)

from engine import build_board_snapshot  # noqa: E402
from providers import FyersProvider, YahooProvider  # noqa: E402
from providers.nse_bhavcopy import fetch_eod_bhavcopy_oi  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
UNIVERSE_PATH = os.path.join(PROTO_DIR, "config", "fno_universe.json")
OUT_DIR = os.path.join(PROTO_DIR, "dashboard", "data")
os.makedirs(OUT_DIR, exist_ok=True)
BOARD_PATH = os.path.join(OUT_DIR, "board.json")
RANK_STATE_PATH = os.path.join(PROTO_DIR, "cache", "prev_ranks.json")


def push_to_cloudflare(payload_bytes: bytes, push_url: str, token: str):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(push_url, data=payload_bytes, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        print(f"[Cloudflare Push] HTTP {resp.status} -> {push_url}")


def run_once(provider, stocks: list[dict], push_url: str = "", push_token: str = "") -> dict:
    t0 = time.time()
    prev_ranks = {}
    if os.path.exists(RANK_STATE_PATH):
        try:
            prev_ranks = json.load(open(RANK_STATE_PATH, "r", encoding="utf-8"))
        except Exception:
            prev_ranks = {}

    baselines = provider.fetch_daily_avg_moves(stocks, lookback_days=55)
    intraday_map = provider.fetch_intraday_5m(stocks)
    eod_oi = fetch_eod_bhavcopy_oi([s["symbol"] for s in stocks])
    snap = build_board_snapshot(
        stocks,
        baselines,
        intraday_map,
        provider.name,
        prev_ranks=prev_ranks,
        eod_oi_payload=eod_oi,
    )
    next_ranks = snap.pop("_next_ranks", {})

    os.makedirs(os.path.dirname(RANK_STATE_PATH), exist_ok=True)
    with open(RANK_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(next_ranks, f)

    payload_bytes = json.dumps(snap, separators=(",", ":")).encode("utf-8")
    tmp_path = BOARD_PATH + ".tmp"
    with open(tmp_path, "wb") as f:
        f.write(payload_bytes)
    os.replace(tmp_path, BOARD_PATH)

    if push_url:
        try:
            push_to_cloudflare(payload_bytes, push_url, push_token)
        except Exception as e:
            print(f"[Cloudflare Push] ERROR: {e}")

    m = snap["meta"]
    print(
        f"[{m['generated_at_ist']}] {m['provider']} | OI:{m['oi_mode']}({m['oi_date']}) | "
        f"{m['market_status']} ({m['session_date']} {m['latest_bar_ist']}) | "
        f"{m['total_stocks']} F&O | ▲{m['bull_count']} ▼{m['bear_count']} | "
        f"Clean: {m['clean_bull_count']}B/{m['clean_bear_count']}S | Picks: {m['picks_count']} | "
        f"EventRisk: {m['event_risk_count']} | {len(payload_bytes)/1024:.1f}KB | {time.time()-t0:.1f}s"
    )
    if m["bull_count"] + m["bear_count"] > 0:
        b_picks = [f"{x['symbol']}({x['chg_pct']:+.2f}%)" for x in snap["bullish"] if x["is_pick"]]
        s_picks = [f"{x['symbol']}({x['chg_pct']:+.2f}%)" for x in snap["bearish"] if x["is_pick"]]
        print(f"  Bull Picks: {b_picks}")
        print(f"  Bear Picks: {s_picks}")
    return snap


def main():
    parser = argparse.ArgumentParser(description="OrderBlock Prototype Scanner (Yahoo / Fyers)")
    parser.add_argument("--provider", choices=["yahoo", "fyers"], default=os.environ.get("OB_PROVIDER", "yahoo"))
    parser.add_argument("--once", action="store_true", help="Run a single scan and exit")
    parser.add_argument("--loop", action="store_true", help="Run continuously during market hours")
    parser.add_argument("--interval", type=int, default=300, help="Refresh interval seconds (default 300 = 5m)")
    parser.add_argument("--push-url", default=os.environ.get("OB_CF_PUSH_URL", ""))
    parser.add_argument("--push-token", default=os.environ.get("OB_CF_PUSH_TOKEN", ""))
    args = parser.parse_args()

    with open(UNIVERSE_PATH, "r", encoding="utf-8") as f:
        uni = json.load(f)
    stocks = uni["stocks"]
    print(f"Loaded {len(stocks)} NSE F&O stocks | Provider: {args.provider.upper()} | Interval: {args.interval}s")

    provider = YahooProvider() if args.provider == "yahoo" else FyersProvider()

    if args.once or not args.loop:
        run_once(provider, stocks, args.push_url, args.push_token)
        return

    while True:
        now = datetime.now(IST)
        try:
            run_once(provider, stocks, args.push_url, args.push_token)
        except Exception as e:
            print(f"[{now.strftime('%H:%M:%S IST')}] Scan error: {e}")
        time.sleep(max(60, args.interval))


if __name__ == "__main__":
    main()
