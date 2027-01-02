# Market Study Worker — Forward Research Report

**Last Updated:** 2027-01-02 03:18:03 UTC  
**Total Forward Signals Logged:** 48  
**Total Scored Forward Outcomes (>=24h):** 16  
**Fee Model:** Kraken 0.8%/side (1.6% RT), Solana DEX 1.5%/side (3.0% RT). All returns below are **net of fees**.

## Per-Study Forward Summary (100% Out-of-Sample)

| Study | Forward Signals | Scored 24h (n) | 24h Win Rate | Avg 24h Net % | Avg 24h Net R | Scored 72h (n) | Avg 72h Net % | Flag (n>=30 & +Net) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `S1_Kraken_R5c` (Kraken R5c / R5a / R3 Multi-Timeframe Observer) | 0 | 0 | — | — | — | 0 | — | waiting |
| `S2_Solana_SweepBOS` (Solana Sweep -> Reclaim -> BOS (5m)) | 0 | 0 | — | — | — | 0 | — | waiting |
| `S3_New_Launches` (New Coin Launches (Solana RugCheck + Kraken New Listings)) | 8 | 3 | 33.3% | -27.84% | -1.392R | 0 | — | collecting |
| `S4_Top_Movers` (Top-Mover Momentum (Kraken & Solana: Immediate vs Pullback)) | 38 | 13 | 15.4% | -20.33% | -1.226R | 0 | — | collecting |
| `S5_Copy_Trade` (Solana Top-10 Wallet Copy-Trade (1-5m Delay)) | 1 | 0 | — | — | — | 0 | — | collecting |
| `S6_TV_Indicators_Approx` (TradingView Indicators Approx (Trend VP + Smart Liquidity Zones)) | 1 | 0 | — | — | — | 0 | — | collecting |

## Flagged Positive Forward Studies (n >= 30)

- None yet (requires `n >= 30` scored forward outcomes with positive average net return).

## Per-Rule Breakdown

| Study | Rule | Scored n | 24h Win Rate | Avg 24h Net % | Avg 24h Net R | Avg Max Gain 24h | Avg Max DD 24h |
|---|---|---:|---:|---:|---:|---:|---:|
| `S3_New_Launches` | `Solana_Launch_RugOK` | 3 | 33.3% | -27.84% | -1.392R | +27.99% | -37.46% |
| `S4_Top_Movers` | `Kraken_Gainer_Immediate` | 7 | 28.6% | -6.48% | -0.540R | +8.08% | -9.86% |
| `S4_Top_Movers` | `Solana_Gainer_Immediate` | 6 | 0.0% | -36.48% | -2.027R | +14.29% | -35.56% |

## Latest Worker Run Telemetry

- Mode: `hourly` at `2027-01-02 03:18:03 UTC`
- `S1_Kraken_R5c`: `{'pairs_scanned': 60, 'signals': 0}`
- `S2_Solana_SweepBOS`: `{'candidates': 19, 'checked': 15, 'gecko_ohlcv_ok': 7, 'signals': 0}`
- `S3_Kraken_New`: `{'known_pairs': 587, 'new_listings': 0}`
- `S3_Solana_Launches`: `{'fresh_liq20k': 2, 'rug_passed': 1}`
- `S4_Top_Movers`: `{'kraken_gainers': 1, 'kraken_pullbacks': 0, 'solana_gainers': 3, 'solana_pullbacks': 0}`
- `S5_Copy_Trade`: `{'buys_detected': 0, 'rpc_checked': 8, 'signals_logged': 0, 'source': 'kolscan:30d_requested(page_tf=1d)', 'wallets_tracked': 10}`
- `S6_TV_Indicators_Approx`: `{'pairs_scanned': 60, 'signals': 0}`
- `Scorer`: `{'scored_updated': 16, 'total_outcomes': 16}`
- `kraken_universe`: `{'all_online_usd': 587, 'eligible_dv50k': 169}`
- `new_signals_appended`: `5`

## Notes & Known Approximations

- **Study 5 (Copy-Trade):** Uses public Kolscan leaderboard + Solana mainnet public RPC (`getSignaturesForAddress` / `getTransaction`) with no API keys. GMGN/Solscan block headless HTTP with Cloudflare 403 and Birdeye requires a paid key. Public Solana RPC may rate-limit under heavy bursts; failures are logged cleanly without halting other studies.
- **Study 6 (TradingView Indicators):** AlgoAlpha Trend Volume Profile (`33, 21, hlc3, 48, 30, 5, 20, 40`) and Smart Liquidity Zones PRO (`5, 30, 30, 0.15, 0.1`) are closed-source TradingView indicators. This study implements a documented open-source approximation (hlc3 EMA 21/33 + rolling 48-bar 30-bin volume profile POC/VAH/VAL + 5-bar pivot liquidity zones & sweeps across W/D/4H/2H/1H).
- **Strict Read-Only:** No exchange API keys are used and no orders are placed.
