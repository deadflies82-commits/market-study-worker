"""Study 4: Top-Mover Momentum (Kraken & Solana highest % gainers: immediate vs pullback after 4H BOS)."""
import time
import numpy as np
from .common import make_signal, utc_now
from .kraken_lib import fetch_kraken_ohlc, compute_tf_features
from .solana_lib import DexScreener

TOP_N_KRAKEN = 5
TOP_N_SOLANA = 5


def run_study(eligible_kraken: list[dict], ohlc_cache: dict) -> tuple[list[dict], dict]:
    signals = []
    now = utc_now()
    bucket_4h = (now // (4 * 3600)) * (4 * 3600)

    # 1. Kraken top 24h % gainers (dv_24h >= $50k, chg >= +8%)
    k_gainers = sorted(
        [x for x in eligible_kraken if x["chg_24h_pct"] >= 8.0],
        key=lambda x: -x["chg_24h_pct"]
    )[:TOP_N_KRAKEN]

    k_pb_hits = 0
    for item in k_gainers:
        pair = item["pair"]
        sym = item["sym"]
        px = item["last_px"]
        if px <= 0:
            continue
        meta = {"chg_24h_pct": round(item["chg_24h_pct"], 2), "dv_24h": round(item["dv_24h"], 1)}
        # Variant A: Immediate entry
        signals.append(make_signal(
            "S4_Top_Movers", "Kraken_Gainer_Immediate", "kraken", sym, pair,
            bucket_4h, px, px * 0.88, 0.12, item["chg_24h_pct"], meta
        ))
        # Variant B: Pullback after 4H BOS
        h4 = fetch_kraken_ohlc(pair, 240, ohlc_cache)
        if h4 is not None and len(h4) >= 35:
            f4 = compute_tf_features(h4, k_swing=3)
            j = len(h4) - 1
            recent_bos = (f4["bars_since_bos"][j] <= 6)
            pulled_back = (f4["pullback_retest"][j] == 1) or (h4[j, 3] <= f4["ema20"][j] * 1.015 and h4[j, 4] >= f4["ema20"][j] * 0.99)
            if recent_bos and pulled_back:
                k_pb_hits += 1
                stop_px = float(min(h4[max(0, j - 3):j + 1, 3])) * 0.995
                risk_pct = max(0.05, min(0.25, (px - stop_px) / px))
                signals.append(make_signal(
                    "S4_Top_Movers", "Kraken_Gainer_4H_BOS_Pullback", "kraken", sym, pair,
                    int(h4[j, 0]), px, stop_px, risk_pct, item["chg_24h_pct"], meta
                ))
        time.sleep(0.15)

    # 2. Solana top 24h % gainers from DexScreener trending/boosted
    dex = DexScreener()
    mints = list(dex.discovery_mints())[:50]
    pairs_by_mint = dex.pairs(mints)
    sol_rows = []
    for mint, plist in pairs_by_mint.items():
        best = None
        for p in plist:
            liq = float((p.get("liquidity") or {}).get("usd") or 0)
            vol = float((p.get("volume") or {}).get("h24") or 0)
            chg = float((p.get("priceChange") or {}).get("h24") or 0)
            px = float(p.get("priceUsd") or 0)
            if liq >= 20_000 and vol >= 50_000 and px > 0 and chg >= 15.0:
                if best is None or liq > float((best.get("liquidity") or {}).get("usd") or 0):
                    best = p
        if best is not None:
            sol_rows.append((mint, best, float((best.get("priceChange") or {}).get("h24") or 0)))

    sol_rows.sort(key=lambda x: -x[2])
    s_pb_hits = 0
    for mint, bp, chg24 in sol_rows[:TOP_N_SOLANA]:
        sym = (bp.get("baseToken") or {}).get("symbol") or mint[:6]
        px = float(bp.get("priceUsd") or 0)
        chg1h = float((bp.get("priceChange") or {}).get("h1") or 0)
        chg6h = float((bp.get("priceChange") or {}).get("h6") or 0)
        meta = {
            "pool": bp.get("pairAddress"),
            "chg_24h_pct": round(chg24, 2),
            "chg_6h_pct": round(chg6h, 2),
            "chg_1h_pct": round(chg1h, 2),
            "liq_usd": round(float((bp.get("liquidity") or {}).get("usd") or 0), 1),
        }
        # Variant A: Immediate
        signals.append(make_signal(
            "S4_Top_Movers", "Solana_Gainer_Immediate", "solana", sym, mint,
            bucket_4h, px, px * 0.82, 0.18, chg24, meta
        ))
        # Variant B: Pullback (strong 24h/6h impulse + short-term 1h pullback -3% to -25%)
        if chg6h >= 10.0 and -25.0 <= chg1h <= -3.0:
            s_pb_hits += 1
            signals.append(make_signal(
                "S4_Top_Movers", "Solana_Gainer_Pullback", "solana", sym, mint,
                bucket_4h, px, px * 0.82, 0.18, chg24, meta
            ))

    return signals, {
        "kraken_gainers": len(k_gainers), "kraken_pullbacks": k_pb_hits,
        "solana_gainers": min(len(sol_rows), TOP_N_SOLANA), "solana_pullbacks": s_pb_hits,
    }
