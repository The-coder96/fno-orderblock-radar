# OrderBlock Proto (`Yahoo + NSE BhavCopy EOD OI` → `Fyers Prime Ready` + `Cloudflare UI`)

Isolated prototype inside `orderblock_proto/`. Leaves your existing RRG project (`src/`, `docs/`, `data/`, `.github/`, `backtest/`) untouched and uses **0 Fyers API calls** by default.

## Quick Local Run
```powershell
# 1. Refresh F&O universe (218 NSE F&O stocks)
python orderblock_proto/build_universe.py

# 2. Run one live Yahoo + NSE BhavCopy EOD OI scan
python orderblock_proto/scanner.py --once

# 3. Preview dashboard locally
cd orderblock_proto/dashboard
python -m http.server 8787
# Open http://localhost:8787
```

Continuous 5-minute loop during market hours:
```powershell
python orderblock_proto/scanner.py --loop --interval 300
```

## Deploy to Cloudflare (Worker + KV + Static Dashboard)
1. Install Wrangler: `npm install -g wrangler && wrangler login`
2. Create KV namespace: `wrangler kv namespace create OB_KV`
3. Paste the returned `id` into `orderblock_proto/cloudflare/wrangler.toml`.
4. Set secret push token:
   ```powershell
   cd orderblock_proto/cloudflare
   wrangler secret put OB_PUSH_TOKEN
   wrangler deploy
   ```
5. Push live snapshots from Python:
   ```powershell
   python orderblock_proto/scanner.py --loop --interval 300 `
     --push-url https://orderblock-proto.<your-subdomain>.workers.dev/api/board `
     --push-token <YOUR_OB_PUSH_TOKEN>
   ```

## Switching to Fyers Later (Zero UI / Engine Changes)
Uses separate `OB_FYERS_*` environment variables so your existing RRG workflow is never affected:
- **Standard Free Plan (safe 5m/10m polling, hard cap 500 calls/day):**
  ```powershell
  $env:OB_FYERS_APP_ID="YOUR_SECOND_APP_ID"
  $env:OB_FYERS_ACCESS_TOKEN="YOUR_ACCESS_TOKEN"
  $env:OB_FYERS_PLAN="standard"
  python orderblock_proto/scanner.py --provider fyers --loop --interval 600
  ```
- **Fyers Prime (₹499/mo + GST: 500 req/min, 5L req/day, 1,000 symbols/quote -> 1 call for all 218 F&O stocks):**
  ```powershell
  $env:OB_FYERS_PLAN="prime"
  python orderblock_proto/scanner.py --provider fyers --loop --interval 60
  ```
