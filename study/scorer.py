"""Forward outcome scorer (24h / 72h / 7d net of fees) for Kraken and Solana signals."""
import json
import os
import time
from .common import (
    load_csv, save_outcomes, compute_window_metrics, utc_now,
    KRAKEN_RT_FEE_PCT, SOLANA_RT_FEE_PCT
)
from .kraken_lib import fetch_kraken_ohlc
from .solana_lib import GeckoTerminal, DexScreener


def score_all_outcomes(out_dir: str, ohlc_cache: dict | None = None) -> dict:
    sig_path = os.path.join(out_dir, "signals.csv")
    out_path = os.path.join(out_dir, "outcomes.csv")
    sigs = load_csv(sig_path)
    if not sigs:
        return {"scored_updated": 0, "total_outcomes": 0}

    existing = {r["signal_id"]: r for r in load_csv(out_path)}
    now = utc_now()
    if ohlc_cache is None:
        ohlc_cache = {}

    gecko = GeckoTerminal()
    dex = DexScreener()
    sol_bars_cache = {}
    dex_price_cache = {}
    updated = 0

    for s in sigs:
        sid = s["signal_id"]
        if sid in existing and existing[sid].get("status") == "complete_7d":
            continue
        ts0 = int(float(s["ts_utc"]))
        age_h = (now - ts0) / 3600.0
        if age_h < 24.0:
            continue

        venue = s["venue"]
        rt_fee = KRAKEN_RT_FEE_PCT if venue == "kraken" else SOLANA_RT_FEE_PCT
        entry_px = float(s["entry_px"])
        risk_pct = float(s["risk_pct"]) if s.get("risk_pct") else (0.12 if venue == "kraken" else 0.20)
        bars = None

        if venue == "kraken":
            h1 = fetch_kraken_ohlc(s["pair_or_mint"], 60, ohlc_cache)
            if h1 is not None and len(h1) > 0:
                bars = h1.tolist()
            time.sleep(0.15)
        else:
            meta = {}
            try:
                meta = json.loads(s.get("meta_json") or "{}")
            except Exception:
                pass
            pool = meta.get("pool")
            mint = s["pair_or_mint"]
            if pool:
                if pool not in sol_bars_cache:
                    j = gecko.get(f"/networks/solana/pools/{pool}/ohlcv/hour", {"aggregate": 1, "limit": 200, "currency": "usd"}) or {}
                    rows = ((j.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
                    sol_bars_cache[pool] = sorted(rows)
                bars = sol_bars_cache.get(pool) or None
            if not bars:
                if mint not in dex_price_cache:
                    pm = dex.pairs([mint]).get(mint) or []
                    best = max(pm, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0), default=None)
                    dex_price_cache[mint] = float(best.get("priceUsd") or 0) if best else 0.0
                cur_px = dex_price_cache.get(mint, 0.0)
                if cur_px > 0:
                    bars = [[ts0 + 3600, entry_px, max(entry_px, cur_px), min(entry_px, cur_px), cur_px, 0.0]]

        if not bars:
            continue

        r24, mg24, md24, nr24 = compute_window_metrics(bars, ts0, entry_px, risk_pct, rt_fee, 24, age_h)
        r72, mg72, md72, nr72 = compute_window_metrics(bars, ts0, entry_px, risk_pct, rt_fee, 72, age_h)
        r7d, mg7d, md7d, nr7d = compute_window_metrics(bars, ts0, entry_px, risk_pct, rt_fee, 168, age_h)
        if r24 == "":
            continue

        status = "complete_7d" if age_h >= 168 else ("scored_72h" if age_h >= 72 else "scored_24h")
        existing[sid] = {
            "signal_id": sid, "study": s["study"], "rule": s["rule"], "venue": venue,
            "symbol": s["symbol"], "pair_or_mint": s["pair_or_mint"], "ts_utc": ts0,
            "entry_px": s["entry_px"], "stop_px": s["stop_px"], "risk_pct": s["risk_pct"],
            "rt_fee_pct": rt_fee,
            "ret_24h_net_pct": r24, "max_gain_24h_pct": mg24, "max_dd_24h_pct": md24, "net_r_24h": nr24,
            "ret_72h_net_pct": r72, "max_gain_72h_pct": mg72, "max_dd_72h_pct": md72, "net_r_72h": nr72,
            "ret_7d_net_pct": r7d, "max_gain_7d_pct": mg7d, "max_dd_7d_pct": md7d, "net_r_7d": nr7d,
            "status": status, "scored_at_utc": now,
        }
        updated += 1

    if existing:
        save_outcomes(out_dir, existing)
    return {"scored_updated": updated, "total_outcomes": len(existing)}
