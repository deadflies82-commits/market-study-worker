"""Study 3: New Coin Launches (Solana RugCheck-verified + Kraken newly listed)."""
import os
import time
from .common import make_signal, load_json, save_json, utc_now
from .solana_lib import DexScreener, JupiterTokens, RugCheck, rug_verdict

MIN_LIQ_USD = 20_000.0
MAX_AGE_HOURS = 72.0


def run_solana_launches(max_check: int = 25) -> tuple[list[dict], dict]:
    dex = DexScreener()
    jup = JupiterTokens()
    rc = RugCheck()
    now_ms = int(time.time() * 1000)

    mints = set(dex.discovery_mints())
    for item in (jup.recent() or [])[:30]:
        if isinstance(item, dict) and item.get("id"):
            mints.add(item["id"])

    pairs_by_mint = dex.pairs(list(mints)[:60])
    fresh = []
    for mint, plist in pairs_by_mint.items():
        best = None
        for p in plist:
            liq = float((p.get("liquidity") or {}).get("usd") or 0)
            created_ms = p.get("pairCreatedAt")
            if not created_ms or liq < MIN_LIQ_USD:
                continue
            age_h = (now_ms - int(created_ms)) / 3_600_000.0
            if 0.05 <= age_h <= MAX_AGE_HOURS:
                if best is None or liq > float((best.get("liquidity") or {}).get("usd") or 0):
                    best = p
        if best is not None:
            fresh.append((mint, best))

    fresh.sort(key=lambda x: -float((x[1].get("liquidity") or {}).get("usd") or 0))
    signals = []
    passed = 0
    for mint, bp in fresh[:max_check]:
        rep = rc.report(mint)
        ok_rug, reasons, rinfo = rug_verdict(rep, max_top10=35.0, min_lp_locked=80.0)
        if not ok_rug:
            continue
        passed += 1
        sym = (bp.get("baseToken") or {}).get("symbol") or mint[:6]
        px = float(bp.get("priceUsd") or 0)
        if px <= 0:
            continue
        created_s = int(int(bp["pairCreatedAt"]) / 1000)
        age_h = round((utc_now() - created_s) / 3600.0, 2)
        liq = float((bp.get("liquidity") or {}).get("usd") or 0)
        vol24 = float((bp.get("volume") or {}).get("h24") or 0)
        meta = {
            "pool": bp.get("pairAddress"),
            "age_h": age_h,
            "liq_usd": round(liq, 1),
            "vol_24h": round(vol24, 1),
            "top10_pct": rinfo.get("top10"),
            "lp_locked_pct": rinfo.get("lp_locked"),
            "rug_score": rinfo.get("score"),
        }
        # Deduplicate per mint per launch (bar_ts = pair creation hour)
        launch_bucket = (created_s // 3600) * 3600
        signals.append(make_signal(
            "S3_New_Launches", "Solana_Launch_RugOK", "solana", sym, mint,
            launch_bucket, px, px * 0.80, 0.20, round(liq / 10000.0, 2), meta
        ))

    return signals, {"fresh_liq20k": len(fresh), "rug_passed": passed}


def run_kraken_new_listings(all_usd_pairs: dict, state_dir: str) -> tuple[list[dict], dict]:
    state_path = os.path.join(state_dir, "known_kraken_pairs.json")
    known = load_json(state_path, {})
    now = utc_now()
    signals = []

    if not known:
        # First run: initialize baseline so future runs catch every newly listed pair
        known = {p: now for p in all_usd_pairs.keys()}
        save_json(state_path, known)
        return signals, {"baseline_initialized": len(known), "new_listings": 0}

    new_pairs = [p for p in all_usd_pairs.keys() if p not in known]
    for p in new_pairs:
        known[p] = now
        row = all_usd_pairs[p]
        if row["last_px"] <= 0:
            continue
        meta = {"dv_24h": round(row["dv_24h"], 1), "chg_24h_pct": round(row["chg_24h_pct"], 2)}
        day_bucket = (now // 86400) * 86400
        signals.append(make_signal(
            "S3_New_Launches", "Kraken_New_Listing", "kraken", row["sym"], p,
            day_bucket, row["last_px"], row["last_px"] * 0.85, 0.15, round(row["dv_24h"] / 50000.0, 2), meta
        ))
    if new_pairs:
        save_json(state_path, known)
    return signals, {"known_pairs": len(known), "new_listings": len(new_pairs)}
