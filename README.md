# Market Study Worker

Automated, read-only, 24/7 forward trading-rule research worker running on GitHub Actions using **public market data only**.

- **No exchange API keys** and **no secrets**.
- **No orders placed** — strictly signal logging and forward out-of-sample (OOS) outcome scoring.
- Results (`signals.csv`, `outcomes.csv`, `REPORT.md`, and state JSON) are committed automatically to the `results` branch.

## Studies

1. **S1_Kraken_R5c**: Multi-timeframe Kraken observer (`R5c_AdaptiveW_4H`, `R5a_StrictW_4H`, `R3_Practical_4H`) across W/D/4H/2H/1H.
2. **S2_Solana_SweepBOS**: Solana 5m liquidity sweep -> reclaim -> bullish BOS scanner (DexScreener + Jupiter v2 + GeckoTerminal + RugCheck).
3. **S3_New_Launches**: New coin launches on Solana passing RugCheck (mint/freeze authority revoked, LP locked >= 80%, top-10 holder concentration <= 35%, liquidity >= $20k, age <= 72h) plus newly listed Kraken USD pairs.
4. **S4_Top_Movers**: Top 24h % gainers on Kraken and Solana, comparing immediate entry vs. pullback after 4H BOS.
5. **S5_Copy_Trade**: Top-10 Solana wallets from public Kolscan leaderboard tracked via Solana mainnet public RPC, simulating 1-5 minute delayed copy entries.
6. **S6_TV_Indicators_Approx**: Documented approximation of closed-source TradingView indicators — AlgoAlpha Trend Volume Profile (`33, 21, hlc3, 48, 30, 5, 20, 40`) and Smart Liquidity Zones PRO (`5, 30, 30, 0.15, 0.1`) — with BOS & liquidity sweeps across W/D/4H/2H/1H.

## Fee & Scoring Model

Every logged signal is scored forward at **24h**, **72h**, and **7d** for close return (net of round-trip fees), max gain, max drawdown, and net R:
- **Kraken:** 0.8% per side (1.6% round-trip)
- **Solana DEX:** 1.5% per side (3.0% round-trip)

`REPORT.md` on the `results` branch flags any study that is net-positive on forward data with `n >= 30`.

## Schedule

- **Hourly (`hourly-study.yml`):** `7 * * * *` (all 6 studies + outcome scoring + `REPORT.md`)
- **Every 15 min (`fast-scan.yml`):** `*/15 * * * *` (fast new-launch + copy-trade wallet scans + `REPORT.md`)
